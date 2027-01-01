/* PaSSHport: module of freerdp-proxy, the relay of the remote desktops.
 *
 * A client is first sent to our screens (lobby.c, screen.py). They redirect it
 * with a number: the name of the socket of this session (session.py), which
 * gives the server to open. The socket stays open as long as the session: when
 * one side closes it, the other one stops.
 *
 * What the server sends is written in a file, never what the user types nor
 * the clipboard. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>
#include <freerdp/freerdp.h>
#include <freerdp/session.h>
#include <freerdp/transport_io.h>
#include <freerdp/crypto/certificate.h>
#include <freerdp/server/proxy/proxy_context.h>
#include <freerdp/server/proxy/proxy_modules_api.h>
#include <winpr/crypto.h>
#include <winpr/synch.h>
#include <winpr/sysinfo.h>
#include <winpr/thread.h>
#include "limits.h"
#define LOG(...) do { fprintf(stderr, "[relay] " __VA_ARGS__); fputc('\n', stderr); fflush(stderr); } while (0)

#define MAX_SESSIONS 1000
#define LOBBY_PORT 3391
#define NUMBER 32 /* characters of the number of a session */
#define SECRET 64 /* characters of the secret of service.py */
#define MAX_WAITING 100 /* connections which have not said who they are */
#define MAX_WAITING_PEER 20 /* the ones of one address */
#define WAITING_TIME 60 /* seconds: more than HandshakeTimeout of service.py */
#define MAX_PIXELS_LOGIN 256000000ull /* all the clients who are not logged in yet */
#define MAX_PIXELS_PEER 72000000ull   /* the ones of one address */

typedef struct
{
	proxyData* pdata;
	rdpContext* client; /* side of the server */
	int fd;             /* session.py, -1 before */
	HANDLE watcher;
	FILE* rec;
	BOOL wait; /* the authentication is not recorded, nor over */
	int clip_index, clip;
	UINT64 pixels;
	char peer[64];
} Session;

static Session sessions[MAX_SESSIONS];

typedef struct
{
	const proxyData* pdata;
	UINT64 end;
	char peer[64];
} Waiting;

static Waiting waiting[MAX_WAITING];
static CRITICAL_SECTION lock;
static rdpTransportIo original;
static proxyPluginsManager* manager;
static const char* run_dir;
static char secret[SECRET + 1]; /* our screens only listen to us */
static pSaveSessionInfo save_info;

static Session* find(const proxyData* pdata, const rdpContext* c)
{
	Session* found = NULL;
	EnterCriticalSection(&lock);
	for (int i = 0; i < MAX_SESSIONS && !found; i++)
		if ((pdata && sessions[i].pdata == pdata) || (c && sessions[i].client == c))
			found = &sessions[i];
	LeaveCriticalSection(&lock);
	return found;
}

/* The connections before the screens ****************************************/
static BOOL local(const char* peer)
{
	/* the browsers all come from this machine */
	return !strcmp(peer, "127.0.0.1") || !strcmp(peer, "::1");
}

/* It talks, or it is over */
static void arrived(const proxyData* pdata)
{
	EnterCriticalSection(&lock);
	for (int i = 0; i < MAX_WAITING; i++)
		if (waiting[i].pdata == pdata)
			waiting[i].pdata = NULL;
	LeaveCriticalSection(&lock);
}

/* Each one keeps a thread and some memory */
static BOOL enter(proxyPlugin* p, proxyData* pdata, void* arg)
{
	const freerdp_peer* peer = arg;
	Waiting* w = NULL;
	int same = 0;
	(void)p;
	EnterCriticalSection(&lock);
	for (int i = 0; i < MAX_WAITING; i++)
	{
		if (!waiting[i].pdata || GetTickCount64() > waiting[i].end)
			w = w ? w : &waiting[i];
		else if (!strncmp(waiting[i].peer, peer->hostname, sizeof(waiting[i].peer) - 1))
			same++;
	}
	if (!local(peer->hostname) && same >= MAX_WAITING_PEER)
		w = NULL;
	if (w)
	{
		w->end = GetTickCount64() + WAITING_TIME * 1000;
		snprintf(w->peer, sizeof(w->peer), "%s", peer->hostname);
		w->pdata = pdata;
	}
	LeaveCriticalSection(&lock);
	if (!w)
		LOG("%s: too many connections", peer->hostname);
	return w != NULL;
}

/* The recording ***********************************************************/
/* Format of FreeRDP (libfreerdp/core/streamdump.c): video.c reads it with it */
static UINT32 crc_table[256];

static void crc_start(void)
{
	for (UINT32 i = 0; i < 256; i++)
	{
		UINT32 c = i;
		for (int k = 0; k < 8; k++)
			c = (c >> 1) ^ (0xEDB88320 & -(c & 1));
		crc_table[i] = c;
	}
}

static BOOL record(FILE* f, const BYTE* data, UINT64 size)
{
	UINT64 now = GetTickCount64();
	BYTE from_server = 0;
	UINT32 crc = ~0u;
	for (UINT64 i = 0; i < size; i++)
		crc = crc_table[(crc ^ data[i]) & 0xff] ^ (crc >> 8);
	crc = ~crc;
	return fwrite(&now, 8, 1, f) == 1 && fwrite(&from_server, 1, 1, f) == 1 && fwrite(&crc, 4, 1, f) == 1 &&
	       fwrite(&size, 8, 1, f) == 1 && fwrite(data, 1, size, f) == size &&
	       fflush(f) == 0; /* nothing lost if the relay stops */
}

/* Number of the clipboard channel, given by the server in its first answer
 * (SC_NET block): 1003 is the screen, the others follow, but nothing says so */
static int clipboard(const BYTE* d, size_t len, int index)
{
	if (index < 0)
		return -1;
	for (size_t i = 0; i + 8 <= len; i++)
		if (d[i] == 0x03 && d[i + 1] == 0x0c)
		{
			size_t size = d[i + 2] | (d[i + 3] << 8), count = d[i + 6] | (d[i + 7] << 8);
			if (count <= 31 && (size_t)index < count && size >= 8 + 2 * count && size <= 12 + 2 * count &&
			    i + size <= len)
				return d[i + 8 + 2 * index] | (d[i + 9 + 2 * index] << 8);
		}
	return -2;
}

static int read_pdu(rdpTransport* t, wStream* s)
{
	int rc = original.ReadPdu(t, s);
	if (rc <= 0)
		return rc;
	Session* x = find(NULL, transport_get_context(t));
	if (!x || !x->rec)
		return rc;
	const BYTE* d = Stream_Buffer(s);
	size_t len = Stream_Length(s);
	if (x->wait)
	{
		/* first answer of the server after the authentication (MCS) */
		if (len < 10 || d[0] != 3 || d[7] != 0x7f || d[8] != 0x66)
			return rc;
		x->clip = clipboard(d, len, x->clip_index);
		/* always numbered like this, and freerdp-proxy counts on it. Another
		 * number would hide something else from the recording */
		if (x->clip == -2 || (x->clip >= 0 && x->clip != 1004 + x->clip_index))
		{
			LOG("%s: channels not understood, stopped", x->pdata->session_id);
			return -1;
		}
		x->wait = FALSE;
		/* the account is accepted */
		if (send(x->fd, "O\n", 2, MSG_NOSIGNAL) != 2)
			return -1;
	}
	/* people copy passwords */
	if (len > 12 && d[0] == 3 && d[7] == 0x68 && ((d[10] << 8) | d[11]) == x->clip)
		return rc;
	if (!record(x->rec, d, len))
	{
		LOG("%s: the recording can't be written, stopped", x->pdata->session_id);
		return -1;
	}
	return rc;
}

/* session.py **************************************************************/
static BOOL receive(int fd, void* p, size_t n)
{
	for (BYTE* b = p; n;)
	{
		ssize_t r = recv(fd, b, n, 0);
		if (r <= 0)
			return FALSE;
		b += r;
		n -= r;
	}
	return TRUE;
}

static int session_open(const char* number)
{
	struct sockaddr_un a = { .sun_family = AF_UNIX };
	struct timeval wait = { .tv_sec = 15 };
	if (strlen(number) != NUMBER || strspn(number, "0123456789abcdef") != NUMBER)
		return -1;
	if (snprintf(a.sun_path, sizeof(a.sun_path), "%s/%s", run_dir, number) >= (int)sizeof(a.sun_path))
		return -1;
	int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
	if (fd < 0)
		return -1;
	setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof(wait));
	if (connect(fd, (struct sockaddr*)&a, sizeof(a)))
	{
		close(fd);
		return -1;
	}
	return fd;
}

/* Stopped by session.py: end of the access, or an admin */
static DWORD WINAPI watch(LPVOID p)
{
	Session* x = p;
	struct timeval never = { 0 };
	char c;
	setsockopt(x->fd, SOL_SOCKET, SO_RCVTIMEO, &never, sizeof(never));
	while (recv(x->fd, &c, 1, 0) > 0)
		;
	manager->AbortConnect(manager, x->pdata);
	return 0;
}

/* Steps of a session ******************************************************/
static BOOL fetch(proxyPlugin* p, proxyData* pdata, void* arg)
{
	proxyFetchTargetEventInfo* e = arg;
	(void)p, (void)pdata;
	e->target_address = _strdup("127.0.0.1");
	e->target_port = LOBBY_PORT;
	e->fetch_method = PROXY_FETCH_TARGET_USE_CUSTOM_ADDR;
	return e->target_address != NULL;
}

static char* fingerprint(const char* pem)
{
	rdpCertificate* cert = freerdp_certificate_new_from_pem(pem);
	char* print = cert ? freerdp_certificate_get_fingerprint_by_hash(cert, "sha256") : NULL;
	freerdp_certificate_free(cert);
	return print;
}

/* Before the password is sent. session.py asks passhportd, which remembers the
 * certificate of each server. Not ClientX509Certificate: a plugin inside
 * FreeRDP always answers no after ours */
static int certificate(freerdp* i, const BYTE* data, size_t length, const char* host, UINT16 port, DWORD flags)
{
	Session* x = find(NULL, i->context);
	char line[128], answer = 'N';
	(void)flags;
	if (!x)
		return 0;
	char* pem = x->watcher ? NULL : calloc(1, length + 1); /* once for a session */
	if (!pem)
		return 0;
	memcpy(pem, data, length);
	char* print = fingerprint(pem);
	if (x->fd < 0) /* our own screens, not another program of this machine */
	{
		char* mine = fingerprint(x->pdata->config->CertificatePEM);
		BOOL same = print && mine && !strcmp(print, mine) && !strcmp(host, "127.0.0.1") && port == LOBBY_PORT;
		free(mine);
		free(print);
		free(pem);
		return same;
	}
	int n = print ? snprintf(line, sizeof(line), "C%s\n", print) : 0;
	BOOL ok = n > 0 && n < (int)sizeof(line) && send(x->fd, line, n, MSG_NOSIGNAL) == n &&
	          receive(x->fd, &answer, 1) && answer == 'Y';
	free(print);
	free(pem);
	/* From now on, session.py says nothing more until the end */
	if (ok && !x->watcher)
		ok = (x->watcher = CreateThread(NULL, 0, watch, x, 0, NULL)) != NULL;
	return ok;
}

/* Windows gives a cookie to come back without password: not for the user */
static BOOL session_info(rdpContext* c, UINT32 type, const void* data)
{
	return type == INFO_TYPE_LOGON_EXTENDED_INF || save_info(c, type, data);
}

static BOOL ready(proxyPlugin* p, proxyData* pdata, void* arg)
{
	Session* x = NULL;
	UINT64 size = pixels(pdata->ps->settings), all = size, same = size;
	const char* peer = pdata->ps->peer->hostname;
	BOOL here = local(peer);
	rdpSettings* s = pdata->pc->settings;
	const rdpSettings* front = pdata->ps->settings;
	const char* user = freerdp_settings_get_string(front, FreeRDP_Username);
	const char* password = freerdp_settings_get_string(front, FreeRDP_Password);
	(void)p, (void)arg;
	arrived(pdata);
	EnterCriticalSection(&lock);
	for (int i = 0; i < MAX_SESSIONS; i++)
	{
		if (!sessions[i].pdata)
			x = x ? x : &sessions[i];
		else if (sessions[i].fd < 0)
		{
			all += sessions[i].pixels;
			if (!strncmp(sessions[i].peer, peer, sizeof(sessions[i].peer) - 1))
				same += sessions[i].pixels;
		}
	}
	if (size > MAX_PIXELS || all > MAX_PIXELS_LOGIN || (!here && same > MAX_PIXELS_PEER))
		x = NULL;
	if (x)
	{
		memset(x, 0, sizeof(*x));
		x->fd = -1;
		x->client = pdata->pc;
		x->pdata = pdata;
		x->pixels = size;
		snprintf(x->peer, sizeof(x->peer), "%s", peer);
	}
	LeaveCriticalSection(&lock);
	if (!x)
	{
		LOG("%s: screen too large, or too many clients", peer);
		return FALSE;
	}
	x->client->instance->VerifyX509Certificate = certificate;
	if (pdata->ps->update->SaveSessionInfo != session_info)
	{
		save_info = pdata->ps->update->SaveSessionInfo; /* the same for every client */
		pdata->ps->update->SaveSessionInfo = session_info;
	}
	/* Ticket of passh-rdp: the password, or the user name (macOS). Another
	 * password is for nobody: it is not kept */
	if (password && !strncmp(password, "t-", 2))
		user = password;
	BOOL ok = freerdp_settings_set_string(s, FreeRDP_Username, user && *user ? user : "-") &&
	       freerdp_settings_set_string(s, FreeRDP_Password, secret) &&
	       /* who is there, for the screens */
	       freerdp_settings_set_string(s, FreeRDP_Domain, pdata->ps->peer->hostname) &&
	       /* every certificate goes through certificate() */
	       freerdp_settings_set_bool(s, FreeRDP_IgnoreCertificate, FALSE) &&
	       freerdp_settings_set_bool(s, FreeRDP_AutoAcceptCertificate, FALSE) &&
	       freerdp_settings_set_bool(s, FreeRDP_ExternalCertificateManagement, TRUE);
	if (!ok) /* freerdp-proxy frees the client itself, without end() */
	{
		EnterCriticalSection(&lock);
		memset(x, 0, sizeof(*x));
		LeaveCriticalSection(&lock);
	}
	return ok;
}

/* The other side has said its size, nothing is allocated yet. A server too can
 * give any number */
static BOOL connected(proxyPlugin* p, proxyData* pdata, void* arg)
{
	(void)p, (void)arg;
	if (possible(pdata->pc->settings))
		return TRUE;
	LOG("%s: screen too large", pdata->session_id);
	return FALSE;
}

static BOOL redirect(proxyPlugin* p, proxyData* pdata, void* arg)
{
	Session* x = find(pdata, NULL);
	rdpContext* c = pdata->pc;
	rdpSettings* s = c->settings;
	const char* number = freerdp_settings_get_string(s, FreeRDP_Username);
	UINT32 size = 0;
	char *text = NULL, *part[6];
	BOOL ok = FALSE;
	(void)p, (void)arg;
	/* Only once, by our screens: a server can't send the user elsewhere */
	if (!x || x->fd >= 0 || !number || (x->fd = session_open(number)) < 0)
	{
		LOG("%s: redirection refused", pdata->session_id);
		return FALSE;
	}
	if (!receive(x->fd, &size, 4) || size > 5000 || !(text = calloc(1, size + 1)) || !receive(x->fd, text, size))
		goto out;
	/* host, port, domain, login, password, file: each one ends with a zero */
	char* at = text;
	for (int i = 0; i < 6; i++)
	{
		if (at >= text + size)
			goto out;
		part[i] = at;
		at += strlen(at) + 1;
	}
	x->wait = TRUE;
	x->clip_index = -1;
	umask(027);
	if (!(x->rec = fopen(part[5], "wbx"))) /* no recording, no session */
	{
		LOG("%s: %s can't be created", pdata->session_id, part[5]);
		goto out;
	}
	ok = freerdp_settings_set_string(s, FreeRDP_ServerHostname, part[0]) &&
	     freerdp_settings_set_uint32(s, FreeRDP_ServerPort, atoi(part[1])) &&
	     freerdp_settings_set_string(s, FreeRDP_Domain, part[2]) &&
	     freerdp_settings_set_string(s, FreeRDP_Username, part[3]) &&
	     freerdp_settings_set_string(s, FreeRDP_Password, part[4]) &&
	     freerdp_settings_set_bool(s, FreeRDP_AutoLogonEnabled, TRUE) &&
	     freerdp_settings_set_bool(s, FreeRDP_NlaSecurity, TRUE) && /* what Windows wants */
	     /* xrdp 0.10 sends a wrong flag here: always join the channels */
	     freerdp_settings_set_bool(s, FreeRDP_SupportSkipChannelJoin, FALSE) &&
	     /* FreeRDP can't replay it */
	     freerdp_settings_set_bool(s, FreeRDP_CompressionEnabled, FALSE);
	if (ok)
	{
		const rdpTransportIo* io = freerdp_get_io_callbacks(c);
		rdpTransportIo mine = *io;
		original = *io; /* the same for every session */
		mine.ReadPdu = read_pdu;
		ok = freerdp_set_io_callbacks(c, &mine);
	}
out:
	if (text)
		memset(text, 0, size);
	free(text);
	return ok;
}

/* The channels of the session, needed to read the recording */
static BOOL channels(proxyPlugin* p, proxyData* pdata, void* arg)
{
	Session* x = find(pdata, NULL);
	rdpSettings* s = pdata->pc->settings;
	(void)p, (void)arg;
	if (!x || x->fd < 0)
		return TRUE;
	x->clip_index = -1;
	for (UINT32 k = 0; k < freerdp_settings_get_uint32(s, FreeRDP_ChannelCount); k++)
	{
		const CHANNEL_DEF* d = freerdp_settings_get_pointer_array(s, FreeRDP_ChannelDefArray, k);
		char line[16];
		int n = snprintf(line, sizeof(line), "H%.8s\n", d->name);
		if (send(x->fd, line, n, MSG_NOSIGNAL) != n)
			return FALSE;
		if (!strcmp(d->name, "cliprdr"))
			x->clip_index = (int)k;
	}
	return TRUE;
}

/* The side of the server is over: why, if the desktop was never opened */
static BOOL over(proxyPlugin* p, proxyData* pdata, void* arg)
{
	Session* x = find(pdata, NULL);
	(void)p;
	if (x && x->fd >= 0 && (x->wait || !x->rec))
	{
		char line[128];
		const char* why = freerdp_get_last_error_name(freerdp_get_last_error((rdpContext*)arg));
		int n = snprintf(line, sizeof(line), "E%.100s\n", why ? why : "?");
		if (send(x->fd, line, n, MSG_NOSIGNAL) != n)
			LOG("%s: %s", pdata->session_id, line);
	}
	return TRUE;
}

static BOOL end(proxyPlugin* p, proxyData* pdata, void* arg)
{
	Session* x = find(pdata, NULL);
	(void)p, (void)arg;
	arrived(pdata);
	if (!x)
		return TRUE;
	if (x->fd >= 0)
		shutdown(x->fd, SHUT_RDWR);
	if (x->watcher)
	{
		(void)WaitForSingleObject(x->watcher, INFINITE);
		(void)CloseHandle(x->watcher);
	}
	/* The thread of the client is over */
	rdpContext* client = pdata->client_thread ? x->client : NULL;
	EnterCriticalSection(&lock);
	if (x->rec)
		fclose(x->rec);
	if (x->fd >= 0)
		close(x->fd);
	memset(x, 0, sizeof(*x));
	LeaveCriticalSection(&lock);
	/* freerdp-proxy 3.35.1 forgets it: memory, files, and the password */
	if (client)
		freerdp_client_context_free(client);
	return TRUE;
}

static BOOL read_secret(void)
{
	char name[200];
	(void)snprintf(name, sizeof(name), "%s/secret", run_dir);
	FILE* f = fopen(name, "r");
	BOOL ok = f && fread(secret, 1, SECRET, f) == SECRET;
	if (f)
		fclose(f);
	return ok;
}

FREERDP_API BOOL proxy_module_entry_point(proxyPluginsManager* m, void* unused)
{
	proxyPlugin p = { 0 };
	(void)unused;
	run_dir = getenv("PASSHPORT_RDP_RUN");
	if (!run_dir || !read_secret())
		return FALSE;
	InitializeCriticalSection(&lock);
	crc_start();
	manager = m;
	p.name = "passhport";
	p.description = "PaSSHport";
	p.ServerFetchTargetAddr = fetch;
	p.ServerSessionInitialize = enter;
	p.ServerPostConnect = ready;
	p.ClientPostConnect = connected;
	p.ClientRedirect = redirect;
	p.ClientLoadChannels = channels;
	p.ClientUninitConnect = over;
	p.ServerSessionEnd = end;
	return m->RegisterPlugin(m, &p);
}

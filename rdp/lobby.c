/* PaSSHport: screens shown before the desktop of a server.
 *
 * A very small RDP server, only for the relay on this machine: it sends the
 * pictures drawn by screen.py and gives it the keys and the clicks. At the end,
 * it redirects the relay to the session prepared by session.py.
 *
 * lobby DIRECTORY CERTIFICATE KEY */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>
#include <freerdp/freerdp.h>
#include <freerdp/listener.h>
#include <freerdp/peer.h>
#include <freerdp/redirection.h>
#include <freerdp/codec/planar.h>
#include <freerdp/crypto/certificate.h>
#include <freerdp/crypto/privatekey.h>
#include <freerdp/channels/wtsvc.h>
#include <freerdp/channels/channels.h>
#include <winpr/ssl.h>
#include <winpr/thread.h>
#include <winpr/synch.h>
#include <winpr/sysinfo.h>
#include <winpr/wtsapi.h>
#define LOG(...) do { fprintf(stderr, "[lobby] " __VA_ARGS__); fputc('\n', stderr); fflush(stderr); } while (0)

#define PORT 3391
#define MAX_W 3840
#define MAX_H 2400
#define NUMBER 32 /* characters of the number of a session */

#define SECRET 64 /* characters of the secret of service.py */

static const char *run_dir, *cert_file, *key_file;
static char secret[SECRET + 1];

typedef struct
{
	rdpContext context;
	BYTE* img;
	int w, h;
	int fd; /* screen.py */
	HANDLE event;
	int done;
	UINT64 pending;
	BITMAP_PLANAR_CONTEXT* planar;
	BYTE raw[64 * 64 * 4];
	BYTE tile[64 * 64 * 4 + 64];
} Lobby;

static BOOL draw(freerdp_peer* c, int x, int y, int w, int h)
{
	Lobby* l = (Lobby*)c->context;
	int right = MIN(x + w, l->w), bottom = MIN(y + h, l->h);
	for (int ty = y & ~63; ty < bottom; ty += 64)
		for (int tx = x & ~63; tx < right; tx += 64)
		{
			int tw = MIN(64, l->w - tx), th = MIN(64, l->h - ty);
			int pw = (tw + 3) & ~3, ph = (th + 3) & ~3; /* RDP wants multiples of 4 */
			BITMAP_DATA b = { 0 };
			BITMAP_UPDATE u = { 0 };
			UINT32 size = sizeof(l->tile);
			memset(l->raw, 0, sizeof(l->raw));
			for (int i = 0; i < th; i++)
				memcpy(l->raw + i * pw * 4, l->img + ((ty + i) * l->w + tx) * 4, tw * 4);
			if (!freerdp_bitmap_compress_planar(l->planar, l->raw, PIXEL_FORMAT_BGRX32, pw, ph, pw * 4, l->tile, &size))
				return FALSE;
			b.destLeft = tx;
			b.destTop = ty;
			b.destRight = tx + tw - 1;
			b.destBottom = ty + th - 1;
			b.width = pw;
			b.height = ph;
			b.bitsPerPixel = 32;
			b.compressed = TRUE;
			b.bitmapLength = size;
			b.cbCompMainBodySize = size;
			b.cbScanWidth = pw * 4;
			b.cbUncompressedSize = pw * ph * 4;
			b.bitmapDataStream = l->tile;
			u.number = 1;
			u.rectangles = &b;
			u.skipCompression = TRUE;
			if (!c->context->update->BitmapUpdate(c->context, &u))
				return FALSE;
		}
	return TRUE;
}

static BOOL tell(rdpContext* c, const char* format, ...)
{
	Lobby* l = (Lobby*)c;
	char line[700];
	va_list ap;
	if (l->fd < 0 || l->done)
		return TRUE;
	va_start(ap, format);
	int n = vsnprintf(line, sizeof(line), format, ap);
	va_end(ap);
	return n > 0 && n < (int)sizeof(line) && send(l->fd, line, n, MSG_NOSIGNAL) == n;
}

static BOOL get(int fd, void* p, size_t n)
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

static void hex(char* out, const char* text)
{
	strcpy(out, "-");
	for (int i = 0; text && text[i] && i < 100; i++)
		sprintf(out + i * 2, "%02x", (BYTE)text[i]);
}

static BOOL activate(freerdp_peer* c)
{
	Lobby* l = (Lobby*)c->context;
	rdpSettings* s = c->context->settings;
	struct sockaddr_un a = { .sun_family = AF_UNIX };
	struct timeval wait = { .tv_sec = 5 };
	/* given by relay.c: ticket or name of the user, and address of the client */
	char user[201], address[201];
	if (l->fd >= 0) /* once is enough */
		return TRUE;
	/* Another program of this machine would choose the address of its client */
	const char* given = freerdp_settings_get_string(s, FreeRDP_Password);
	if (!given || strcmp(given, secret) != 0)
	{
		LOG("refused: it is not the relay");
		return FALSE;
	}
	/* Several big screens: only the first one. Nobody is logged in yet, and
	 * these pictures take a lot of memory */
	l->w = MIN(freerdp_settings_get_uint32(s, FreeRDP_DesktopWidth), MAX_W);
	l->h = MIN(freerdp_settings_get_uint32(s, FreeRDP_DesktopHeight), MAX_H);
	if (l->w < 200 || l->h < 200 || !(l->img = calloc(l->w, (size_t)l->h * 4)))
		return FALSE;
	hex(user, freerdp_settings_get_string(s, FreeRDP_Username));
	hex(address, freerdp_settings_get_string(s, FreeRDP_Domain));
	snprintf(a.sun_path, sizeof(a.sun_path), "%s/screen", run_dir);
	l->fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
	setsockopt(l->fd, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof(wait));
	setsockopt(l->fd, SOL_SOCKET, SO_SNDTIMEO, &wait, sizeof(wait));
	if (connect(l->fd, (struct sockaddr*)&a, sizeof(a)))
		return FALSE;
	l->event = CreateFileDescriptorEvent(NULL, FALSE, FALSE, l->fd, WINPR_FD_READ);
	l->pending = GetTickCount64() + 800; /* drawn a little later: the real client may not be ready */
	return tell(c->context, "hello %d %d %u %u %s %s\n", l->w, l->h, freerdp_settings_get_uint32(s, FreeRDP_DesktopScaleFactor),
	            freerdp_settings_get_uint32(s, FreeRDP_KeyboardLayout), user, address);
}

static BOOL post(freerdp_peer* c)
{
	return TRUE;
}

static BOOL leave(freerdp_peer* c, const char* number)
{
	Lobby* l = (Lobby*)c->context;
	UINT32 bad = 0;
	l->done = 1;
	/* black, in case the desktop is smaller than the screen */
	memset(l->img, 0, (size_t)l->w * l->h * 4);
	draw(c, 0, 0, l->w, l->h);
	rdpRedirection* r = redirection_new();
	redirection_set_flags(r, LB_TARGET_NET_ADDRESS | LB_USERNAME);
	redirection_set_string_option(r, LB_TARGET_NET_ADDRESS, "127.0.0.1");
	redirection_set_string_option(r, LB_USERNAME, number);
	BOOL ok = redirection_settings_are_valid(r, &bad) && c->SendServerRedirection(c, r);
	if (!ok)
		LOG("redirection refused: %x", bad);
	redirection_free(r);
	return ok;
}

/* One message of screen.py: a part of the picture, or where to go */
static BOOL from_screen(freerdp_peer* c)
{
	Lobby* l = (Lobby*)c->context;
	BYTE kind;
	char number[NUMBER + 1] = "";
	UINT16 b[4];
	if (!get(l->fd, &kind, 1))
		return FALSE;
	if (kind == 'G')
		return get(l->fd, number, NUMBER) && leave(c, number);
	if (kind != 'F' || !get(l->fd, b, sizeof(b)) || b[0] + b[2] > l->w || b[1] + b[3] > l->h)
		return FALSE;
	for (int i = 0; i < b[3]; i++)
		if (!get(l->fd, l->img + ((size_t)(b[1] + i) * l->w + b[0]) * 4, b[2] * 4))
			return FALSE;
	return l->pending || draw(c, b[0], b[1], b[2], b[3]);
}

static BOOL key(rdpInput* in, UINT16 flags, UINT8 k)
{
	return tell(in->context, "key %u %u\n", flags, k);
}

static BOOL letter(rdpInput* in, UINT16 flags, UINT16 k)
{
	return (flags & KBD_FLAGS_RELEASE) ? TRUE : tell(in->context, "text %u\n", k);
}

static BOOL mouse(rdpInput* in, UINT16 flags, UINT16 x, UINT16 y)
{
	/* the clicks and the wheel, not the moves */
	return (flags & (PTR_FLAGS_DOWN | PTR_FLAGS_WHEEL)) ? tell(in->context, "mouse %u %u %u\n", flags, x, y) : TRUE;
}

static BOOL locks(rdpInput* in, UINT32 flags)
{
	return tell(in->context, "locks %u\n", flags);
}

static DWORD WINAPI run(LPVOID a)
{
	freerdp_peer* c = a;
	c->ContextSize = sizeof(Lobby);
	if (!freerdp_peer_context_new(c))
	{
		freerdp_peer_free(c);
		return 0;
	}
	Lobby* l = (Lobby*)c->context;
	l->fd = -1;
	l->planar = freerdp_bitmap_planar_context_new(PLANAR_FORMAT_HEADER_RLE, 64, 64);
	HANDLE vcm = WTSOpenServerA((LPSTR)c->context);
	rdpSettings* s = c->context->settings;
	freerdp_settings_set_pointer_len(s, FreeRDP_RdpServerRsaKey, freerdp_key_new_from_file(key_file), 1);
	freerdp_settings_set_pointer_len(s, FreeRDP_RdpServerCertificate, freerdp_certificate_new_from_file(cert_file), 1);
	freerdp_settings_set_bool(s, FreeRDP_RdpSecurity, FALSE);
	freerdp_settings_set_bool(s, FreeRDP_TlsSecurity, TRUE);
	freerdp_settings_set_bool(s, FreeRDP_NlaSecurity, FALSE);
	freerdp_settings_set_uint32(s, FreeRDP_ColorDepth, 32);
	c->PostConnect = post;
	c->Activate = activate;
	c->context->input->KeyboardEvent = key;
	c->context->input->MouseEvent = mouse;
	c->context->input->UnicodeKeyboardEvent = letter;
	c->context->input->SynchronizeEvent = locks;
	BOOL ok = l->planar && vcm && c->Initialize(c);
	while (ok)
	{
		HANDLE h[32];
		DWORD n = c->GetEventHandles(c, h, 30);
		h[n++] = WTSVirtualChannelManagerGetEventHandle(vcm);
		if (l->event && !l->done)
			h[n++] = l->event;
		DWORD st = WaitForMultipleObjects(n, h, FALSE, l->pending ? 100 : INFINITE);
		if (st == WAIT_FAILED)
			break;
		if (l->pending && GetTickCount64() >= l->pending)
		{
			l->pending = 0;
			POINTER_SYSTEM_UPDATE arrow = { .type = SYSPTR_DEFAULT };
			if (!draw(c, 0, 0, l->w, l->h) || !c->context->update->pointer->PointerSystem(c->context, &arrow))
				break;
		}
		if (l->event && !l->done && WaitForSingleObject(l->event, 0) == WAIT_OBJECT_0 && !from_screen(c))
			break;
		if (st == WAIT_TIMEOUT)
			continue;
		if (!c->CheckFileDescriptor(c) || !WTSVirtualChannelManagerCheckFileDescriptor(vcm))
			break;
	}
	c->Disconnect(c);
	if (l->event)
		CloseHandle(l->event);
	if (l->fd >= 0)
		close(l->fd);
	free(l->img);
	l->img = NULL;
	freerdp_bitmap_planar_context_free(l->planar);
	WTSCloseServer(vcm);
	freerdp_peer_context_free(c);
	freerdp_peer_free(c);
	return 0;
}

static BOOL accepted(freerdp_listener* l, freerdp_peer* c)
{
	HANDLE t = CreateThread(NULL, 0, run, c, 0, NULL);
	if (t)
		CloseHandle(t);
	return t != NULL;
}

int main(int argc, char** argv)
{
	if (argc != 4)
		return 1;
	run_dir = argv[1];
	cert_file = argv[2];
	key_file = argv[3];
	char name[200];
	(void)snprintf(name, sizeof(name), "%s/secret", run_dir);
	FILE* f = fopen(name, "r");
	if (!f || fread(secret, 1, SECRET, f) != SECRET)
		return 1;
	fclose(f);
	winpr_InitializeSSL(WINPR_SSL_INIT_DEFAULT);
	WTSRegisterWtsApiFunctionTable(FreeRDP_InitWtsApi());
	freerdp_listener* l = freerdp_listener_new();
	if (!l)
		return 2;
	l->PeerAccepted = accepted;
	if (!l->Open(l, "127.0.0.1", PORT))
		return 2;
	while (1)
	{
		HANDLE h[32];
		DWORD n = l->GetEventHandles(l, h, 32);
		if (WaitForMultipleObjects(n, h, FALSE, INFINITE) == WAIT_FAILED || !l->CheckFileDescriptor(l))
			break;
	}
	return 0;
}

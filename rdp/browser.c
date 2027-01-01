/* PaSSHport: remote desktop in the browser (passhweb/webssh.py).
 *
 * A client of our own relay: the rights, the recording and the log are the
 * same as for any other client. Its standard input and output are the socket
 * given by service.py. First line: PORT WIDTH HEIGHT TICKET, then one order
 * per line:
 *   k FLAGS CODE   key         u CODE     letter (UTF-16)
 *   m FLAGS X Y    mouse       s W H      new size of the page
 *   c SIZE         clipboard, then SIZE bytes of text (UTF-8)
 *   a              the last picture is on the screen
 *
 * Standard output: size (4 bytes), kind (1 byte), content:
 *   S w h                 size of the desktop
 *   Z x y w h + data      pixels RGBA, compressed (zlib)
 *   J x y w h + data      jpeg
 *   F                     end of a picture: answer with "a"
 *   P x y w h + data      pointer, RGBA. N: no pointer. D: the usual one
 *   C + text              clipboard of the server */
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>
#include <zlib.h>
#include <freerdp/freerdp.h>
#include <freerdp/client.h>
#include <freerdp/client/channels.h>
#include <freerdp/client/cliprdr.h>
#include <freerdp/client/cmdline.h>
#include <freerdp/client/disp.h>
#include <freerdp/client/rdpgfx.h>
#include <freerdp/channels/channels.h>
#include <freerdp/codec/color.h>
#include <freerdp/crypto/certificate.h>
#include <freerdp/gdi/gdi.h>
#include <freerdp/gdi/gfx.h>
#include <freerdp/graphics.h>
#include <winpr/clipboard.h>
#include <winpr/string.h>
#include <winpr/sysinfo.h>
#undef WITH_SIMD
#define XMD_H /* jpeglib.h: INT32 is already known */
#include <jpeglib.h>
#include "limits.h"

#define TILE 64
#define MAX_ASKED_W 7680u
#define MAX_ASKED_H 4320u
#define INTERVAL 25 /* milliseconds between two pictures */
#define WAITING 2   /* pictures sent, not on the screen yet */
#define MAX_TEXT (4 * 1024 * 1024)

typedef struct
{
	rdpClientContext common;
	FILE* out;
	BYTE* sent; /* what the browser has */
	BYTE* dirty;
	int w, h, tw, th;
	BOOL changed;
	int waiting;
	UINT64 last;
	DispClientContext* disp;
	UINT32 want_w, want_h;
	UINT64 want_at;
	CliprdrClientContext* clip;
	WCHAR* ours; /* text copied on the computer of the user */
	size_t ours_size;
} Browser;

typedef struct
{
	rdpPointer pointer;
	BYTE* rgba;
} Pointer;

/* Standard output **********************************************************/
static BOOL say(Browser* b, char kind, const void* head, size_t head_size, const void* data, size_t size)
{
	UINT32 total = (UINT32)(1 + head_size + size);
	return fwrite(&total, 4, 1, b->out) == 1 && fputc(kind, b->out) != EOF &&
	       (!head_size || fwrite(head, head_size, 1, b->out) == 1) && (!size || fwrite(data, size, 1, b->out) == 1);
}

static BOOL say_size(Browser* b)
{
	UINT16 size[2] = { b->w, b->h };
	return say(b, 'S', size, sizeof(size), NULL, 0) && fflush(b->out) == 0;
}

/* The pictures *************************************************************/
/* What is sent is remembered: a new size starts from nothing */
static BOOL prepare(Browser* b)
{
	rdpGdi* g = b->common.context.gdi;
	b->w = g->width;
	b->h = g->height;
	b->tw = (b->w + TILE - 1) / TILE;
	b->th = (b->h + TILE - 1) / TILE;
	free(b->sent);
	free(b->dirty);
	b->sent = calloc(b->w, (size_t)b->h * 4);
	b->dirty = malloc((size_t)b->tw * b->th);
	if (!b->sent || !b->dirty)
		return FALSE;
	memset(b->dirty, 2, (size_t)b->tw * b->th); /* 2: even if it looks the same */
	b->changed = TRUE;
	return say_size(b);
}

static void touch(Browser* b, int x, int y, int w, int h)
{
	int right = MIN(x + w, b->w), bottom = MIN(y + h, b->h);
	if (!b->dirty)
		return;
	for (int ty = MAX(y, 0) / TILE; ty * TILE < bottom; ty++)
		for (int tx = MAX(x, 0) / TILE; tx * TILE < right; tx++)
			if (!b->dirty[ty * b->tw + tx])
				b->dirty[ty * b->tw + tx] = 1;
	b->changed = TRUE;
}

static BOOL end_paint(rdpContext* c)
{
	Browser* b = (Browser*)c;
	HGDI_WND wnd = c->gdi->primary->hdc->hwnd;
	if (wnd->invalid->null)
		return TRUE;
	for (int i = 0; i < wnd->ninvalid; i++)
		touch(b, wnd->cinvalid[i].x, wnd->cinvalid[i].y, wnd->cinvalid[i].w, wnd->cinvalid[i].h);
	wnd->invalid->null = TRUE;
	wnd->ninvalid = 0;
	return TRUE;
}

static BOOL begin_paint(rdpContext* c)
{
	HGDI_WND wnd = c->gdi->primary->hdc->hwnd;
	wnd->invalid->null = TRUE;
	wnd->ninvalid = 0;
	return TRUE;
}

/* The same place in what the browser has? Updated on the way */
static BOOL same(Browser* b, int tx, int ty)
{
	rdpGdi* g = b->common.context.gdi;
	int x = tx * TILE, y = ty * TILE, w = MIN(TILE, b->w - x), h = MIN(TILE, b->h - y);
	BOOL equal = b->dirty[ty * b->tw + tx] != 2;
	for (int i = 0; i < h; i++)
	{
		const BYTE* now = g->primary_buffer + (size_t)(y + i) * g->stride + x * 4;
		BYTE* before = b->sent + ((size_t)(y + i) * b->w + x) * 4;
		if (equal && !memcmp(now, before, w * 4))
			continue;
		equal = FALSE;
		memcpy(before, now, w * 4);
	}
	b->dirty[ty * b->tw + tx] = 0;
	return equal;
}

/* Exact when it is small (texts, windows), jpeg for photos and videos */
static BOOL send_part(Browser* b, int x, int y, int w, int h)
{
	size_t raw = (size_t)w * h * 4;
	uLongf size = compressBound(raw);
	UINT16 place[4] = { x, y, w, h };
	BYTE *rgba = malloc(raw), *packed = malloc(size), *at = rgba;
	BOOL ok = FALSE;
	if (!rgba || !packed)
		goto out;
	for (int i = 0; i < h; i++)
	{
		const BYTE* line = b->sent + ((size_t)(y + i) * b->w + x) * 4;
		for (int k = 0; k < w; k++, line += 4, at += 4)
		{
			at[0] = line[2];
			at[1] = line[1];
			at[2] = line[0];
			at[3] = 255;
		}
	}
	if (compress2(packed, &size, rgba, raw, 1) != Z_OK)
		goto out;
	if (size < raw / 6 || size < 4000)
	{
		ok = say(b, 'Z', place, sizeof(place), packed, size);
		goto out;
	}
	struct jpeg_compress_struct j;
	struct jpeg_error_mgr e;
	unsigned char* jpeg = NULL;
	unsigned long jpeg_size = 0;
	j.err = jpeg_std_error(&e);
	jpeg_create_compress(&j);
	jpeg_mem_dest(&j, &jpeg, &jpeg_size);
	j.image_width = w;
	j.image_height = h;
	j.input_components = 4;
	j.in_color_space = JCS_EXT_RGBX;
	jpeg_set_defaults(&j);
	jpeg_set_quality(&j, 88, TRUE);
	j.comp_info[0].h_samp_factor = j.comp_info[0].v_samp_factor = 1; /* sharp texts */
	jpeg_start_compress(&j, TRUE);
	while (j.next_scanline < j.image_height)
	{
		JSAMPROW row = rgba + (size_t)j.next_scanline * w * 4;
		jpeg_write_scanlines(&j, &row, 1);
	}
	jpeg_finish_compress(&j);
	jpeg_destroy_compress(&j);
	ok = say(b, 'J', place, sizeof(place), jpeg, jpeg_size);
	free(jpeg);
out:
	free(rgba);
	free(packed);
	return ok;
}

static BOOL send_picture(Browser* b)
{
	BOOL some = FALSE;
	b->changed = FALSE;
	b->last = GetTickCount64();
	for (int ty = 0; ty < b->th; ty++)
		for (int tx = 0; tx < b->tw;)
		{
			/* neighbours in one piece */
			int from = tx;
			while (tx < b->tw && b->dirty[ty * b->tw + tx] && !same(b, tx, ty))
				tx++;
			if (tx == from)
			{
				tx++;
				continue;
			}
			int x = from * TILE, y = ty * TILE;
			if (!send_part(b, x, y, MIN(tx * TILE, b->w) - x, MIN(TILE, b->h - y)))
				return FALSE;
			some = TRUE;
			tx++; /* the one which stopped the loop is the same as before */
		}
	if (!some)
		return TRUE;
	b->waiting++;
	return say(b, 'F', NULL, 0, NULL, 0) && fflush(b->out) == 0;
}

static BOOL desktop_resize(rdpContext* c)
{
	return possible(c->settings) &&
	       gdi_resize(c->gdi, freerdp_settings_get_uint32(c->settings, FreeRDP_DesktopWidth),
	                  freerdp_settings_get_uint32(c->settings, FreeRDP_DesktopHeight)) &&
	       prepare((Browser*)c);
}

/* The pointer **************************************************************/
static BOOL pointer_new(rdpContext* c, rdpPointer* p)
{
	Pointer* mine = (Pointer*)p;
	if (p->width > 384 || p->height > 384 || !(mine->rgba = calloc(p->width, (size_t)p->height * 4)))
		return FALSE;
	return freerdp_image_copy_from_pointer_data(mine->rgba, PIXEL_FORMAT_RGBA32, 0, 0, 0, p->width, p->height,
	                                            p->xorMaskData, p->lengthXorMask, p->andMaskData, p->lengthAndMask,
	                                            p->xorBpp, &c->gdi->palette);
}

static void pointer_free(rdpContext* c, rdpPointer* p)
{
	(void)c;
	free(((Pointer*)p)->rgba);
	((Pointer*)p)->rgba = NULL;
}

static BOOL pointer_set(rdpContext* c, rdpPointer* p)
{
	UINT16 place[4] = { p->xPos, p->yPos, p->width, p->height };
	Browser* b = (Browser*)c;
	return say(b, 'P', place, sizeof(place), ((Pointer*)p)->rgba, (size_t)p->width * p->height * 4) &&
	       fflush(b->out) == 0;
}

static BOOL pointer_none(rdpContext* c)
{
	Browser* b = (Browser*)c;
	return say(b, 'N', NULL, 0, NULL, 0) && fflush(b->out) == 0;
}

static BOOL pointer_usual(rdpContext* c)
{
	Browser* b = (Browser*)c;
	return say(b, 'D', NULL, 0, NULL, 0) && fflush(b->out) == 0;
}

static BOOL pointer_moved(rdpContext* c, UINT32 x, UINT32 y)
{
	(void)c, (void)x, (void)y;
	return TRUE;
}

/* The clipboard: only texts ************************************************/
static UINT offer(Browser* b)
{
	CLIPRDR_FORMAT format = { .formatId = CF_UNICODETEXT };
	CLIPRDR_FORMAT_LIST list = { 0 };
	list.common.msgType = CB_FORMAT_LIST;
	list.numFormats = b->ours ? 1 : 0;
	list.formats = &format;
	return b->clip->ClientFormatList(b->clip, &list);
}

static UINT clip_ready(CliprdrClientContext* x, const CLIPRDR_MONITOR_READY* r)
{
	Browser* b = x->custom;
	CLIPRDR_GENERAL_CAPABILITY_SET general = { .capabilitySetType = CB_CAPSTYPE_GENERAL,
		                                       .capabilitySetLength = 12,
		                                       .version = CB_CAPS_VERSION_2,
		                                       .generalFlags = CB_USE_LONG_FORMAT_NAMES };
	CLIPRDR_CAPABILITIES caps = { 0 };
	(void)r;
	caps.cCapabilitiesSets = 1;
	caps.capabilitySets = (CLIPRDR_CAPABILITY_SET*)&general;
	UINT rc = x->ClientCapabilities(x, &caps);
	return rc ? rc : offer(b);
}

static UINT clip_caps(CliprdrClientContext* x, const CLIPRDR_CAPABILITIES* c)
{
	(void)x, (void)c;
	return CHANNEL_RC_OK;
}

/* The server has something new */
static UINT clip_offered(CliprdrClientContext* x, const CLIPRDR_FORMAT_LIST* list)
{
	CLIPRDR_FORMAT_LIST_RESPONSE yes = { 0 };
	yes.common.msgType = CB_FORMAT_LIST_RESPONSE;
	yes.common.msgFlags = CB_RESPONSE_OK;
	UINT rc = x->ClientFormatListResponse(x, &yes);
	for (UINT32 i = 0; !rc && i < list->numFormats; i++)
		if (list->formats[i].formatId == CF_UNICODETEXT)
		{
			CLIPRDR_FORMAT_DATA_REQUEST ask = { 0 };
			ask.common.msgType = CB_FORMAT_DATA_REQUEST;
			ask.requestedFormatId = CF_UNICODETEXT;
			return x->ClientFormatDataRequest(x, &ask);
		}
	return rc;
}

static UINT clip_accepted(CliprdrClientContext* x, const CLIPRDR_FORMAT_LIST_RESPONSE* r)
{
	(void)x, (void)r;
	return CHANNEL_RC_OK;
}

static UINT clip_given(CliprdrClientContext* x, const CLIPRDR_FORMAT_DATA_RESPONSE* r)
{
	Browser* b = x->custom;
	size_t size = 0;
	if (!(r->common.msgFlags & CB_RESPONSE_OK) || !r->requestedFormatData || r->common.dataLen > MAX_TEXT)
		return CHANNEL_RC_OK;
	char* text = ConvertWCharNToUtf8Alloc((const WCHAR*)r->requestedFormatData, r->common.dataLen / 2, &size);
	if (text)
		(void)(say(b, 'C', NULL, 0, text, strnlen(text, size)) && fflush(b->out) == 0);
	free(text);
	return CHANNEL_RC_OK;
}

static UINT clip_asked(CliprdrClientContext* x, const CLIPRDR_FORMAT_DATA_REQUEST* q)
{
	Browser* b = x->custom;
	CLIPRDR_FORMAT_DATA_RESPONSE r = { 0 };
	r.common.msgType = CB_FORMAT_DATA_RESPONSE;
	r.common.msgFlags = b->ours && q->requestedFormatId == CF_UNICODETEXT ? CB_RESPONSE_OK : CB_RESPONSE_FAIL;
	if (r.common.msgFlags == CB_RESPONSE_OK)
	{
		r.common.dataLen = (UINT32)b->ours_size;
		r.requestedFormatData = (const BYTE*)b->ours;
	}
	return x->ClientFormatDataResponse(x, &r);
}

/* Channels *****************************************************************/
static void connected(void* v, const ChannelConnectedEventArgs* e)
{
	Browser* b = v;
	if (!strcmp(e->name, RDPGFX_DVC_CHANNEL_NAME))
		gdi_graphics_pipeline_init(b->common.context.gdi, e->pInterface);
	else if (!strcmp(e->name, DISP_DVC_CHANNEL_NAME))
		b->disp = e->pInterface;
	else if (!strcmp(e->name, CLIPRDR_SVC_CHANNEL_NAME))
	{
		b->clip = e->pInterface;
		b->clip->custom = b;
		b->clip->MonitorReady = clip_ready;
		b->clip->ServerCapabilities = clip_caps;
		b->clip->ServerFormatList = clip_offered;
		b->clip->ServerFormatListResponse = clip_accepted;
		b->clip->ServerFormatDataRequest = clip_asked;
		b->clip->ServerFormatDataResponse = clip_given;
	}
}

static void disconnected(void* v, const ChannelDisconnectedEventArgs* e)
{
	Browser* b = v;
	if (!strcmp(e->name, RDPGFX_DVC_CHANNEL_NAME))
		gdi_graphics_pipeline_uninit(b->common.context.gdi, e->pInterface);
	else if (!strcmp(e->name, DISP_DVC_CHANNEL_NAME))
		b->disp = NULL;
	else if (!strcmp(e->name, CLIPRDR_SVC_CHANNEL_NAME))
		b->clip = NULL;
}

/* Orders of the browser ****************************************************/
static BOOL order(Browser* b, char* line, const char* text, size_t text_size)
{
	rdpInput* in = b->common.context.input;
	unsigned int x = 0, y = 0, z = 0;
	int n = sscanf(line + 1, "%u %u %u", &x, &y, &z);
	switch (line[0])
	{
		case 'a':
			b->waiting = MAX(b->waiting - 1, 0);
			return TRUE;
		case 'k':
			return n != 2 || freerdp_input_send_keyboard_event(in, x & 0xffff, y & 0xff);
		case 'u':
			return n != 1 || (freerdp_input_send_unicode_keyboard_event(in, 0, x & 0xffff) &&
			                  freerdp_input_send_unicode_keyboard_event(in, KBD_FLAGS_RELEASE, x & 0xffff));
		case 'm':
			return n != 3 || freerdp_input_send_mouse_event(in, x & 0xffff, MIN(y, 0xffff), MIN(z, 0xffff));
		case 's':
			if (n == 2)
			{
				b->want_w = MAX(200, MIN(x, MAX_ASKED_W)) & ~1u;
				b->want_h = MAX(200, MIN(y, MAX_ASKED_H));
				b->want_at = GetTickCount64() + 300; /* once the user stops */
			}
			return TRUE;
		case 'c':
		{
			size_t length = 0;
			WCHAR* w = ConvertUtf8NToWCharAlloc(text, text_size, &length);
			if (!w)
				return TRUE;
			free(b->ours);
			b->ours = w;
			b->ours_size = (length + 1) * sizeof(WCHAR);
			return !b->clip || offer(b) == CHANNEL_RC_OK;
		}
		default:
			return TRUE;
	}
}

/* FALSE at the end of the standard input */
static BOOL read_orders(Browser* b)
{
	static char* text;
	static size_t size, room;
	if (room - size < 65536 && !(text = realloc(text, room = size + 131072)))
		return FALSE;
	/* not O_NONBLOCK: this socket is the standard output too */
	ssize_t n = recv(0, text + size, room - size - 1, MSG_DONTWAIT);
	if (n < 0)
		return errno == EAGAIN || errno == EINTR;
	if (n == 0)
		return FALSE;
	size += n;
	size_t done = 0;
	for (;;)
	{
		char* line = text + done;
		char* end = memchr(line, '\n', size - done);
		if (!end)
			break;
		*end = 0;
		size_t next = end + 1 - text;
		if (line[0] == 'c')
		{
			size_t more = strtoul(line + 1, NULL, 10);
			if (more > MAX_TEXT)
				return FALSE;
			if (size - next < more)
			{
				*end = '\n';
				break;
			}
			if (!order(b, line, end + 1, more))
				return FALSE;
			next += more;
		}
		else if (!order(b, line, NULL, 0))
			return FALSE;
		done = next;
	}
	memmove(text, text + done, size - done);
	size -= done;
	return size < MAX_TEXT + 1000;
}

static void ask_size(Browser* b)
{
	DISPLAY_CONTROL_MONITOR_LAYOUT m = { .Flags = DISPLAY_CONTROL_MONITOR_PRIMARY, .Width = b->want_w,
		                                 .Height = b->want_h, .DesktopScaleFactor = 100, .DeviceScaleFactor = 100 };
	b->want_at = 0;
	if (b->disp && ((int)b->want_w != b->w || (int)b->want_h != b->h))
		(void)b->disp->SendMonitorLayout(b->disp, 1, &m);
}

/* Connection ***************************************************************/
static BOOL pre_connect(freerdp* i)
{
	PubSub_SubscribeChannelConnected(i->context->pubSub, connected);
	PubSub_SubscribeChannelDisconnected(i->context->pubSub, disconnected);
	return TRUE;
}

static BOOL post_connect(freerdp* i)
{
	rdpContext* c = i->context;
	rdpPointer p = { 0 };
	if (!possible(c->settings) || !gdi_init(i, PIXEL_FORMAT_BGRX32))
		return FALSE;
	c->update->BeginPaint = begin_paint;
	c->update->EndPaint = end_paint;
	c->update->DesktopResize = desktop_resize;
	p.size = sizeof(Pointer);
	p.New = pointer_new;
	p.Free = pointer_free;
	p.Set = pointer_set;
	p.SetNull = pointer_none;
	p.SetDefault = pointer_usual;
	p.SetPosition = pointer_moved;
	graphics_register_pointer(c->graphics, &p);
	return prepare((Browser*)c);
}

static void post_disconnect(freerdp* i)
{
	gdi_free(i);
}

static char* fingerprint(const char* pem)
{
	rdpCertificate* cert = freerdp_certificate_new_from_pem(pem);
	char* print = cert ? freerdp_certificate_get_fingerprint_by_hash(cert, "sha256") : NULL;
	freerdp_certificate_free(cert);
	return print;
}

static char* relay_print; /* certificate of our relay */

/* Before the ticket is sent: our relay, not another program of this machine */
static int certificate(freerdp* i, const BYTE* data, size_t length, const char* host, UINT16 port, DWORD flags)
{
	(void)i, (void)host, (void)port, (void)flags;
	char* pem = calloc(1, length + 1);
	if (!pem)
		return 0;
	memcpy(pem, data, length);
	char* print = fingerprint(pem);
	BOOL same = print && relay_print && !strcmp(print, relay_print);
	free(print);
	free(pem);
	return same;
}

static BOOL client_new(freerdp* i, rdpContext* c)
{
	(void)c;
	i->PreConnect = pre_connect;
	i->VerifyX509Certificate = certificate;
	i->PostConnect = post_connect;
	i->PostDisconnect = post_disconnect;
	return TRUE;
}

static char* read_print(const char* path)
{
	static char pem[65536];
	FILE* f = fopen(path, "r");
	size_t n = f ? fread(pem, 1, sizeof(pem) - 1, f) : 0;
	if (f)
		fclose(f);
	return n ? fingerprint(pem) : NULL;
}

int main(int argc, char** argv)
{
	char line[200], ticket[100];
	unsigned int port, width, height;
	if (!limit_memory() || argc != 2 || !(relay_print = read_print(argv[1])))
		return 1;
	/* The ticket is not in the arguments: the others would see it */
	setvbuf(stdin, NULL, _IONBF, 0);
	if (!fgets(line, sizeof(line), stdin) || sscanf(line, "%u %u %u %99s", &port, &width, &height, ticket) != 4)
		return 1;
	RDP_CLIENT_ENTRY_POINTS e = { 0 };
	e.Version = RDP_CLIENT_INTERFACE_VERSION;
	e.Size = sizeof(RDP_CLIENT_ENTRY_POINTS_V1);
	e.ContextSize = sizeof(Browser);
	e.ClientNew = client_new;
	rdpContext* c = freerdp_client_context_new(&e);
	if (!c)
		return 1;
	Browser* b = (Browser*)c;
	b->out = fdopen(dup(1), "wb");
	dup2(2, 1); /* the library also writes on the standard output */
	if (!b->out)
		return 1;
	rdpSettings* s = c->settings;
	UINT32 w = MAX(200, MIN(width, MAX_ASKED_W)) & ~1u, h = MAX(200, MIN(height, MAX_ASKED_H));
	if (!freerdp_settings_set_string(s, FreeRDP_ServerHostname, "127.0.0.1") ||
	    !freerdp_settings_set_uint32(s, FreeRDP_ServerPort, port) ||
	    !freerdp_settings_set_string(s, FreeRDP_Username, "PaSSHport") ||
	    !freerdp_settings_set_string(s, FreeRDP_Password, ticket) ||
	    !freerdp_settings_set_uint32(s, FreeRDP_DesktopWidth, w) ||
	    !freerdp_settings_set_uint32(s, FreeRDP_DesktopHeight, h) ||
	    !freerdp_settings_set_uint32(s, FreeRDP_ColorDepth, 32) ||
	    !freerdp_settings_set_bool(s, FreeRDP_NlaSecurity, FALSE) ||
	    !freerdp_settings_set_bool(s, FreeRDP_RdpSecurity, FALSE) ||
	    !freerdp_settings_set_bool(s, FreeRDP_TlsSecurity, TRUE) ||
	    /* see certificate() */
	    !freerdp_settings_set_bool(s, FreeRDP_IgnoreCertificate, FALSE) ||
	    !freerdp_settings_set_bool(s, FreeRDP_AutoAcceptCertificate, FALSE) ||
	    !freerdp_settings_set_bool(s, FreeRDP_ExternalCertificateManagement, TRUE) ||
	    /* everything in the loop below: nothing here is made for several threads */
	    !freerdp_settings_set_uint32(s, FreeRDP_ThreadingFlags, THREADING_FLAGS_DISABLE_THREADS) ||
	    !freerdp_settings_set_bool(s, FreeRDP_SynchronousStaticChannels, TRUE) ||
	    !freerdp_settings_set_bool(s, FreeRDP_SynchronousDynamicChannels, TRUE) ||
	    !freerdp_settings_set_bool(s, FreeRDP_SoftwareGdi, TRUE) ||
	    !freerdp_settings_set_bool(s, FreeRDP_SupportGraphicsPipeline, TRUE) ||
	    !freerdp_settings_set_bool(s, FreeRDP_SupportDisplayControl, TRUE) ||
	    !freerdp_settings_set_bool(s, FreeRDP_DynamicResolutionUpdate, TRUE) ||
	    !freerdp_settings_set_bool(s, FreeRDP_UnicodeInput, TRUE) ||
	    /* the letters are sent as they are: this layout is only for Ctrl+C... */
	    !freerdp_settings_set_uint32(s, FreeRDP_KeyboardLayout, 0x409) ||
	    !freerdp_settings_set_bool(s, FreeRDP_RedirectClipboard, TRUE) ||
	    !freerdp_settings_set_bool(s, FreeRDP_DeviceRedirection, FALSE) ||
	    !freerdp_settings_set_bool(s, FreeRDP_AudioPlayback, FALSE) ||
	    !freerdp_settings_set_bool(s, FreeRDP_AutoReconnectionEnabled, FALSE))
		return 1;
	memset(ticket, 0, sizeof(ticket));
	memset(line, 0, sizeof(line));
	if (!freerdp_connect(c->instance))
		return 2;
	BOOL ok = TRUE;
	while (ok && !freerdp_shall_disconnect_context(c))
	{
		HANDLE handles[MAXIMUM_WAIT_OBJECTS];
		struct pollfd fds[MAXIMUM_WAIT_OBJECTS + 1] = { { .fd = 0, .events = POLLIN } };
		DWORD n = freerdp_get_event_handles(c, handles, MAXIMUM_WAIT_OBJECTS);
		UINT64 now = GetTickCount64();
		int wait = 1000;
		if (!n)
			break;
		for (DWORD i = 0; i < n; i++)
			fds[i + 1] = (struct pollfd){ .fd = GetEventFileDescriptor(handles[i]), .events = POLLIN };
		if (b->changed && b->waiting < WAITING)
			wait = now - b->last >= INTERVAL ? 0 : (int)(INTERVAL - (now - b->last));
		if (b->want_at)
			wait = MIN(wait, b->want_at > now ? (int)(b->want_at - now) : 0);
		if (poll(fds, n + 1, wait) < 0 && errno != EINTR)
			break;
		if (fds[0].revents)
			ok = read_orders(b);
		if (!freerdp_check_event_handles(c))
			break;
		now = GetTickCount64();
		if (b->want_at && now >= b->want_at)
			ask_size(b);
		if (ok && b->changed && b->waiting < WAITING && now - b->last >= INTERVAL)
			ok = send_picture(b);
	}
	freerdp_disconnect(c->instance);
	freerdp_client_context_free(c);
	return 0;
}

/* PaSSHport: recording of a remote desktop -> pictures for ffmpeg (video.sh).
 *
 * video size FILE          prints the largest screen of the session
 * video play FILE W H FPS  writes raw BGRX pictures on the standard output
 *
 * The recording (relay.c) is given to the client of FreeRDP as if the server
 * was sending it. Quiet moments are cut to 2 seconds. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <freerdp/freerdp.h>
#include <freerdp/client.h>
#include <freerdp/client/channels.h>
#include <freerdp/client/cmdline.h>
#include <freerdp/client/rdpgfx.h>
#include <freerdp/channels/channels.h>
#include <freerdp/event.h>
#include <freerdp/gdi/gdi.h>
#include <freerdp/gdi/gfx.h>
#include <freerdp/transport_io.h>
#include <freerdp/streamdump.h>
#include "limits.h"
#define QUIET 2000

static FILE *out, *idx;
static const char* path;
static int playing, W, H, maxw, maxh, fps = 5;
static UINT64 last, video, frames, shown;
static rdpTransportIo dfl;
static BYTE* canvas;

static void picture(rdpGdi* g)
{
	if (!g || !g->primary_buffer)
		return;
	memset(canvas, 0, (size_t)W * H * 4);
	for (int y = 0; y < MIN(H, g->height); y++)
		memcpy(canvas + (size_t)y * W * 4, g->primary_buffer + (size_t)y * g->stride, MIN(W, g->width) * 4);
	if (fwrite(canvas, 4, (size_t)W * H, out) != (size_t)W * H)
		exit(3);
	shown++;
}

/* Time of the packet just read: same size and content in our own copy of the file */
static UINT64 when(wStream* s)
{
	static BYTE* b;
	static size_t cap;
	UINT64 t, size;
	BYTE dir[5];
	while (fread(&t, 8, 1, idx) == 1 && fread(dir, 5, 1, idx) == 1 && fread(&size, 8, 1, idx) == 1)
	{
		if (size > cap && !(b = realloc(b, cap = size)))
			exit(4);
		if (fread(b, 1, size, idx) != size)
			break;
		if (size == Stream_Length(s) && !memcmp(b, Stream_Buffer(s), size))
			return t;
	}
	return last;
}

static int read_pdu(rdpTransport* t, wStream* s)
{
	rdpContext* c = transport_get_context(t);
	int rc = dfl.ReadPdu(t, s);
	if (rc <= 0)
		return rc;
	UINT64 now = when(s);
	if (last && now > last)
		video += MIN(now - last, QUIET);
	last = now;
	if (c->gdi)
	{
		maxw = MAX(maxw, c->gdi->width);
		maxh = MAX(maxh, c->gdi->height);
		/* what was on the screen until this packet */
		for (; playing && frames * 1000 / fps < video; frames++)
			picture(c->gdi);
	}
	return rc;
}

static BOOL nothing(rdpContext* c)
{
	return TRUE;
}

static BOOL resize(rdpContext* c)
{
	return possible(c->settings) && gdi_resize(c->gdi, freerdp_settings_get_uint32(c->settings, FreeRDP_DesktopWidth),
	                                           freerdp_settings_get_uint32(c->settings, FreeRDP_DesktopHeight));
}

static UINT not_drawn(RdpgfxClientContext* g, const RDPGFX_SURFACE_COMMAND* command)
{
	return CHANNEL_RC_OK;
}

static void connected(void* v, const ChannelConnectedEventArgs* e)
{
	rdpContext* c = v;
	if (strcmp(e->name, RDPGFX_DVC_CHANNEL_NAME))
		return;
	gdi_graphics_pipeline_init(c->gdi, e->pInterface);
	if (!playing) /* only the size of the screen: much faster */
		((RdpgfxClientContext*)e->pInterface)->SurfaceCommand = not_drawn;
}

static void disconnected(void* v, const ChannelDisconnectedEventArgs* e)
{
	rdpContext* c = v;
	if (!strcmp(e->name, RDPGFX_DVC_CHANNEL_NAME))
		gdi_graphics_pipeline_uninit(c->gdi, e->pInterface);
}

/* The same channels as the session, in the same order */
static BOOL channels(freerdp* i)
{
	rdpSettings* s = i->context->settings;
	char name[256], line[512];
	CHANNEL_DEF defs[31] = { 0 };
	UINT32 n = 0;
	if (!freerdp_client_load_addins(i->context->channels, s))
		return FALSE;
	snprintf(name, sizeof(name), "%s.channels", path);
	FILE* f = fopen(name, "r");
	if (!f)
		return TRUE;
	while (n < 31 && fgets(line, sizeof(line), f))
	{
		line[strcspn(line, "\r\n")] = 0;
		snprintf(defs[n].name, sizeof(defs[n].name), "%.7s", line);
		defs[n++].options = CHANNEL_OPTION_INITIALIZED;
	}
	fclose(f);
	for (UINT32 k = 0; k < n; k++)
		if (!freerdp_settings_set_pointer_array(s, FreeRDP_ChannelDefArray, k, &defs[k]))
			return FALSE;
	return freerdp_settings_set_uint32(s, FreeRDP_ChannelCount, n);
}

static BOOL pre(freerdp* i)
{
	if (!stream_dump_register_handlers(i->context, CONNECTION_STATE_MCS_CREATE_REQUEST, FALSE))
		return FALSE;
	const rdpTransportIo* io = freerdp_get_io_callbacks(i->context);
	dfl = *io;
	rdpTransportIo mine = *io;
	mine.ReadPdu = read_pdu;
	if (!freerdp_set_io_callbacks(i->context, &mine))
		return FALSE;
	PubSub_SubscribeChannelConnected(i->context->pubSub, connected);
	PubSub_SubscribeChannelDisconnected(i->context->pubSub, disconnected);
	return TRUE;
}

static BOOL post(freerdp* i)
{
	if (!possible(i->context->settings) || !gdi_init(i, PIXEL_FORMAT_BGRX32))
		return FALSE;
	i->context->update->BeginPaint = nothing;
	i->context->update->EndPaint = nothing;
	i->context->update->DesktopResize = resize;
	return TRUE;
}

static void closed(freerdp* i)
{
	gdi_free(i);
}

static BOOL client_new(freerdp* i, rdpContext* c)
{
	i->PreConnect = pre;
	i->PostConnect = post;
	i->PostDisconnect = closed;
	i->LoadChannels = channels;
	return TRUE;
}

/* Did the reading stop long before the end of the recording? */
static BOOL cut(void)
{
	UINT64 t = last, size;
	BYTE dir[5];
	struct stat st;
	if (fstat(fileno(idx), &st))
		return TRUE;
	/* a last packet not written completely: not counted */
	for (UINT64 k; fread(&k, 8, 1, idx) == 1 && fread(dir, 5, 1, idx) == 1 && fread(&size, 8, 1, idx) == 1; t = k)
	{
		UINT64 at = (UINT64)ftello(idx);
		if (size > (UINT64)st.st_size - at || fseeko(idx, (off_t)(at + size), SEEK_SET))
			break;
	}
	return t > last + QUIET;
}

int main(int argc, char** argv)
{
	if (argc < 3 || !limit_memory())
		return 1;
	path = argv[2];
	playing = !strcmp(argv[1], "play") && argc > 5;
	out = fdopen(dup(1), "wb");
	dup2(2, 1); /* the library also writes on the standard output */
	if (playing)
	{
		W = atoi(argv[3]);
		H = atoi(argv[4]);
		fps = atoi(argv[5]);
		if (W < 1 || H < 1 || W > 16384 || H > 16384 || fps < 1 || !(canvas = malloc((size_t)W * H * 4)))
			return 1;
	}
	if (!(idx = fopen(path, "rb")))
		return 1;
	RDP_CLIENT_ENTRY_POINTS e = { 0 };
	e.Version = RDP_CLIENT_INTERFACE_VERSION;
	e.Size = sizeof(RDP_CLIENT_ENTRY_POINTS_V1);
	e.ContextSize = sizeof(rdpClientContext);
	e.ClientNew = client_new;
	rdpContext* c = freerdp_client_context_new(&e);
	if (!c)
		return 1;
	rdpSettings* s = c->settings;
	freerdp_settings_set_string(s, FreeRDP_ServerHostname, "recording");
	freerdp_settings_set_string(s, FreeRDP_Username, "x");
	freerdp_settings_set_string(s, FreeRDP_Password, "x");
	freerdp_settings_set_bool(s, FreeRDP_TransportDumpReplay, TRUE);
	freerdp_settings_set_bool(s, FreeRDP_TransportDumpReplayNodelay, TRUE);
	freerdp_settings_set_string(s, FreeRDP_TransportDumpFile, path);
	freerdp_settings_set_uint32(s, FreeRDP_ThreadingFlags, THREADING_FLAGS_DISABLE_THREADS); /* the sessions come first */
	freerdp_settings_set_bool(s, FreeRDP_SynchronousStaticChannels, TRUE);
	freerdp_settings_set_bool(s, FreeRDP_SynchronousDynamicChannels, TRUE);
	freerdp_settings_set_bool(s, FreeRDP_SoftwareGdi, TRUE);
	freerdp_settings_set_bool(s, FreeRDP_SupportGraphicsPipeline, TRUE);
	/* asking for nothing special: whatever the client of the session agreed on is accepted */
	freerdp_settings_set_bool(s, FreeRDP_GfxSmallCache, FALSE);
	freerdp_settings_set_bool(s, FreeRDP_GfxThinClient, FALSE);
	freerdp_settings_set_bool(s, FreeRDP_GfxH264, TRUE);
	freerdp_settings_set_bool(s, FreeRDP_GfxAVC444, TRUE);
	freerdp_settings_set_bool(s, FreeRDP_GfxAVC444v2, TRUE);
	freerdp_settings_set_bool(s, FreeRDP_RedirectClipboard, FALSE);
	freerdp_settings_set_bool(s, FreeRDP_DeviceRedirection, FALSE);
	freerdp_settings_set_bool(s, FreeRDP_AudioPlayback, FALSE);
	freerdp_settings_set_bool(s, FreeRDP_NetworkAutoDetect, FALSE);
	freerdp_settings_set_bool(s, FreeRDP_SupportHeartbeatPdu, FALSE);
	freerdp_settings_set_bool(s, FreeRDP_SupportMultitransport, FALSE);
	freerdp_settings_set_bool(s, FreeRDP_AutoReconnectionEnabled, FALSE);
	freerdp_settings_set_uint32(s, FreeRDP_ColorDepth, 32);
	int ok = freerdp_connect(c->instance);
	while (ok && !freerdp_shall_disconnect_context(c))
	{
		HANDLE h[MAXIMUM_WAIT_OBJECTS];
		DWORD n = freerdp_get_event_handles(c, h, MAXIMUM_WAIT_OBJECTS);
		if (!n || WaitForMultipleObjects(n, h, FALSE, 1000) == WAIT_FAILED || !freerdp_check_event_handles(c))
			break;
	}
	if (playing && ok)
		for (int k = 0; k < fps; k++)
			picture(c->gdi); /* last picture, one second */
	fflush(out);
	if (!playing)
		fprintf(out, "%d %d\n", (maxw + 1) & ~1, (maxh + 1) & ~1), fflush(out);
	fprintf(stderr, "[video] connected %d, %.1f s, %llu pictures\n", ok, video / 1000.0, (unsigned long long)shown);
	_exit(!ok ? 2 : playing && cut() ? 5 : 0);
}

/* PaSSHport: FreeRDP keeps the whole screen in memory, 4 bytes for a pixel, and
 * a client or a server can announce any size */
#include <sys/resource.h>
#define MAX_SIDE 16384
#define MAX_PIXELS 36000000ull /* three 4K screens, or one 8K */

static inline UINT64 pixels(const rdpSettings* s)
{
	UINT64 w = freerdp_settings_get_uint32(s, FreeRDP_DesktopWidth);
	UINT64 h = freerdp_settings_get_uint32(s, FreeRDP_DesktopHeight);
	return w <= MAX_SIDE && h <= MAX_SIDE ? w * h : MAX_PIXELS + 1;
}

static inline BOOL possible(const rdpSettings* s)
{
	return pixels(s) <= MAX_PIXELS;
}

/* A server can also ask for many pictures: this program stops, not the others */
static inline BOOL limit_memory(void)
{
	struct rlimit most = { 2000000000, 2000000000 };
	return setrlimit(RLIMIT_DATA, &most) == 0;
}

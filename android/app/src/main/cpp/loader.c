#include <android/dlext.h>
#include <android/log.h>
#include <dlfcn.h>
#include <stdint.h>
#include <sys/mman.h>
#include <SDL3/SDL_hints.h>

typedef int (*sdl_main_fn)(int argc, char **argv);

__attribute__((visibility("default"))) int SDL_main(int argc, char **argv)
{
    uintptr_t base = 0x1000000000ULL;
    size_t slot_size = 0x10000000ULL; /* 256 MB slot at 0x1018000000..0x1028000000 */
    void *slot = mmap((void *)(base + 0x18000000ULL), slot_size, PROT_NONE,
                      MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    if (slot == MAP_FAILED) {
        __android_log_print(ANDROID_LOG_ERROR, "SA1_ERR", "loader: failed to reserve slot at 0x1018000000");
        return 1;
    }

    android_dlextinfo extinfo = {
        .flags = ANDROID_DLEXT_RESERVED_ADDRESS,
        .reserved_addr = slot,
        .reserved_size = slot_size,
    };

    void *lib = android_dlopen_ext("libsa1_engine.so", RTLD_NOW | RTLD_GLOBAL, &extinfo);
    if (!lib) {
        __android_log_print(ANDROID_LOG_ERROR, "SA1_ERR", "loader: dlopen failed: %s", dlerror());
        return 1;
    }

    sdl_main_fn real_main = (sdl_main_fn)dlsym(lib, "SDL_main");
    if (!real_main) {
        __android_log_print(ANDROID_LOG_ERROR, "SA1_ERR", "loader: SDL_main not found in libsa1_engine.so");
        return 1;
    }
SDL_SetHint(SDL_HINT_ORIENTATIONS, "LandscapeLeft LandscapeRight");
    
    return real_main(argc, argv);
}

#include <android/log.h>
int SDL_main(int argc, char *argv[]) {
    __android_log_print(ANDROID_LOG_INFO, "SA1", "Stub booted");
    return 0;
}

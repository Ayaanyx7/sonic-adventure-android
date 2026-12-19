cmake_minimum_required(VERSION 3.22.1)
project(sonic_adventure_android C CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

get_filename_component(REPO_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../../../../.." ABSOLUTE)
set(NATIVE_OUT "${REPO_ROOT}/build/engine/native-android")

find_package(SDL3 REQUIRED CONFIG)

set(ENGINE_CPP_FILES
    "${REPO_ROOT}/engine/runtime/engine.cpp"
    "${REPO_ROOT}/engine/sa1/client.cpp"
    "${REPO_ROOT}/engine/sa1/basic.cpp"
    "${REPO_ROOT}/engine/pc/backend.cpp"
    "${REPO_ROOT}/engine/pc/storage.cpp"
    "${REPO_ROOT}/engine/pc/scene.cpp"
    "${REPO_ROOT}/engine/pc/world.cpp"
    "${REPO_ROOT}/engine/pc/raster.cpp"
    "${REPO_ROOT}/engine/pc/disc.cpp"
    "${REPO_ROOT}/engine/pc/pvr.cpp"
    "${REPO_ROOT}/engine/pc/ninja.cpp"
    "${REPO_ROOT}/engine/pc/png.cpp"
    "${REPO_ROOT}/engine/pc/sound.cpp"
    "${REPO_ROOT}/engine/pc/dsp.cpp"
    "${REPO_ROOT}/engine/pc/window.cpp"
    "${REPO_ROOT}/engine/pc/input.cpp"
)

set(WEAK_OBJ "${CMAKE_CURRENT_BINARY_DIR}/sa1_game_weak.o")
set(ABS_LD "${CMAKE_CURRENT_BINARY_DIR}/dc_abs.ld")
set(GEN_LD_PY "${CMAKE_CURRENT_BINARY_DIR}/gen_dc_abs.py")
file(WRITE "${GEN_LD_PY}" [=[
import shutil, struct, subprocess, sys

nm, objcopy, src, dst, ld = sys.argv[1:6]
out = subprocess.check_output([nm, '-g', src], text=True)
syms = [(int(p[0], 16), p[2]) for line in out.splitlines() if len(p := line.split()) == 3 and p[1] == 'A']
abs_names = {name for _, name in syms}

with open(ld, "w") as out_f:
    out_f.write("syCacheICI_P2_ = 0x10b0000000;\n")
    out_f.write("PROVIDE(eggmanrobo_land = 0);\n")
    for addr, sym in syms:
        out_f.write(f"{sym} = {hex(addr)};\n")

# Weaken globals and strip stale SDL_main so runner.c's SDL_main exports cleanly
subprocess.check_call([objcopy, "--weaken", "--strip-symbol=SDL_main", "--globalize-symbol=eggmanrobo_land", src, dst])

# Patch ELF64 symtab: convert SHN_ABS (0xfff1) symbols in abs_names to SHN_UNDEF (0)
data = bytearray(open(dst, "rb").read())
e_shoff, = struct.unpack_from("<Q", data, 0x28)
e_shentsize, e_shnum = struct.unpack_from("<HH", data, 0x3A)

for i in range(e_shnum):
    sh = e_shoff + i * e_shentsize
    sh_type, = struct.unpack_from("<I", data, sh + 0x04)
    if sh_type == 2:  # SHT_SYMTAB
        sh_offset, sh_size = struct.unpack_from("<QQ", data, sh + 0x18)
        sh_link, _, _, sh_entsize = struct.unpack_from("<IIQQ", data, sh + 0x28)
        str_off, = struct.unpack_from("<Q", data, e_shoff + sh_link * e_shentsize + 0x18)
        for off in range(sh_offset, sh_offset + sh_size, sh_entsize):
            st_name, st_info, st_other, st_shndx, st_value, st_size = struct.unpack_from("<IBBHQQ", data, off)
            end = data.find(b"\x00", str_off + st_name)
            name = data[str_off + st_name:end].decode("utf-8", "replace")
            if st_shndx == 0xFFF1:  # SHN_ABS
                if name in abs_names:
                    # Set st_shndx = 0 (SHN_UNDEF), st_value = 0
                    struct.pack_into("<HQ", data, off + 6, 0, 0)
            elif st_shndx != 0 and (st_info & 0xF) != 3 and name != "SDL_main":  # Defined non-SECTION symbols -> STV_HIDDEN
                data[off + 5] = (st_other & ~0x3) | 2

open(dst, "wb").write(data)
]=])

execute_process(COMMAND python3 "${GEN_LD_PY}" "${CMAKE_NM}" "${CMAKE_OBJCOPY}" "${NATIVE_OUT}/sa1_game.o" "${WEAK_OBJ}" "${ABS_LD}" COMMAND_ERROR_IS_FATAL ANY)

file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/preload.c" [=[
#include <stdint.h>
#include <sys/mman.h>

__attribute__((constructor)) static void reserve_4gb_domain(void) {
    size_t len = 0x200000000ULL; // 8 GB
    void *p = mmap((void *)0x1000000000ULL, 0x100000000ULL, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    if (p != MAP_FAILED) {
        uintptr_t base = (uintptr_t)p;
        uintptr_t aligned = (base + 0xFFFFFFFFULL) & ~0xFFFFFFFFULL;
        if (aligned > base) munmap((void *)base, aligned - base);
        // Open ONLY a 256 MB slot (0x18000000..0x28000000) for libSDL3.so + libmain.so;
        // keep all Dreamcast RAM/register/stack regions (including 0xff000000) locked!
        munmap((void *)(aligned + 0x18000000ULL), 0x10000000ULL);
    }
}

__attribute__((visibility("default"))) void release_reserved_domain(uintptr_t base) {
    munmap((void *)base, 0x18000000ULL);
    munmap((void *)(base + 0x28000000ULL), 0xD8000000ULL);
}
]=])
add_library(preload SHARED "${CMAKE_CURRENT_BINARY_DIR}/preload.c")

add_library(main SHARED
    ${ENGINE_CPP_FILES}
    "${REPO_ROOT}/engine/native/runner.c"
    "${REPO_ROOT}/engine/native/loads.c"
    "${REPO_ROOT}/engine/native/symbols.c"
    "${REPO_ROOT}/engine/native/threads.c"
    "${WEAK_OBJ}"
)

target_compile_options(main PRIVATE
    -fno-exceptions
    -fno-rtti
    -O2
)

target_include_directories(main PRIVATE
    "${REPO_ROOT}/engine/native"
    "${REPO_ROOT}/engine/include"
    "${REPO_ROOT}/engine/runtime"
    "${REPO_ROOT}/engine/sa1"
    "${REPO_ROOT}/engine/pc"
    "${REPO_ROOT}/tools/vulkan/include"
    "${REPO_ROOT}/build/engine/replay"
)

target_compile_definitions(main PRIVATE
    NATIVE_BUILD_DISC=""
)

# Read symbol aliases generated by stubs.py so --defsym maps match native.mk
set(ALIAS_FLAGS "")
if(EXISTS "${NATIVE_OUT}/aliases.txt")
    file(STRINGS "${NATIVE_OUT}/aliases.txt" ALIAS_LINES)
    foreach(LINE IN LISTS ALIAS_LINES)
        string(REGEX MATCHALL "[^ \t]+" PARTS "${LINE}")
        list(LENGTH PARTS LEN)
        if(LEN EQUAL 2)
            list(GET PARTS 0 SYM_A)
            list(GET PARTS 1 SYM_B)
            list(APPEND ALIAS_FLAGS "-Wl,--defsym,${SYM_A}=${SYM_B}")
        endif()
    endforeach()
endif()

target_link_options(main PRIVATE
    -Wl,-T,${ABS_LD}
    -Wl,--no-relax
    -Wl,--export-dynamic
    -Wl,-u,SDL_main
    -Wl,--wrap=pad_scan
    -Wl,--wrap=frame_wait
    -Wl,--wrap=njDrawTriangle3D
    -Wl,--wrap=njDrawPolygon2D
    -Wl,--wrap=njDrawLine3D
    -Wl,--wrap=njDrawTexture
    -Wl,--wrap=njDrawPolygon
    -Wl,--wrap=kmRender
    ${ALIAS_FLAGS}
)

target_link_libraries(main PRIVATE
    preload
    SDL3::SDL3
    vulkan
    android
    log
    dl
    m
)

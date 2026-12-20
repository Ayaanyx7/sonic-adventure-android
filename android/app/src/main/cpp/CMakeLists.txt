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

all_syms = subprocess.check_output([nm, src], text=True).splitlines()
r_sym = next((p[2] for line in all_syms if len(p := line.split()) == 3 and (p[2] == "R" or p[2].startswith("R."))), None)

cmd = [objcopy, "--weaken", "--strip-symbol=SDL_main", "--globalize-symbol=eggmanrobo_land", "--globalize-symbol=F"]
if r_sym:
    cmd.append(f"--globalize-symbol={r_sym}")
subprocess.check_call(cmd + [src, dst])

with open(ld, "w") as out_f:
    out_f.write("PROVIDE(eggmanrobo_land = 0);\n")
    if r_sym and r_sym != "R":
        out_f.write(f"R = {r_sym};\n")
    for addr, sym in syms:
        out_f.write(f"{sym} = {hex(addr)};\n")

data = bytearray(open(dst, "rb").read())
e_shoff, = struct.unpack_from("<Q", data, 0x28)
e_shentsize, e_shnum = struct.unpack_from("<HH", data, 0x3A)

redirects = {
    "syMalloc": "sa1_malloc",
    "syCalloc": "sa1_calloc",
    "syFree": "sa1_free",
}
symtab_idx = None
strtab_data = None
sym_entries = {}

for i in range(e_shnum):
    sh = e_shoff + i * e_shentsize
    sh_type, = struct.unpack_from("<I", data, sh + 0x04)
    if sh_type == 2:
        symtab_idx = i
        sh_offset, sh_size = struct.unpack_from("<QQ", data, sh + 0x18)
        sh_link, _, _, sh_entsize = struct.unpack_from("<IIQQ", data, sh + 0x28)
        str_off, str_size = struct.unpack_from("<QQ", data, e_shoff + sh_link * e_shentsize + 0x18)
        strtab_data = bytearray(data[str_off:str_off + str_size])
        for idx, off in enumerate(range(sh_offset, sh_offset + sh_size, sh_entsize)):
            st_name, st_info, st_other, st_shndx, st_value, st_size = struct.unpack_from("<IBBHQQ", data, off)
            end = data.find(b"\x00", str_off + st_name)
            name = data[str_off + st_name:end].decode("utf-8", "replace")
            if st_shndx == 0xFFF1 and name in abs_names:
                struct.pack_into("<HQ", data, off + 6, 0, 0)
            elif st_shndx != 0 and (st_info & 0xF) != 3 and name not in ("SDL_main", "F", r_sym):
                data[off + 5] = (st_other & ~0x3) | 2
            if name in redirects and st_shndx != 0:
                sym_entries[name] = (idx, st_shndx, st_value)

if symtab_idx is not None and sym_entries:
    # Append undef symbols + R_AARCH64_JUMP26 (283) relocations into .rela.text
    sh_sym = e_shoff + symtab_idx * e_shentsize
    sym_off, sym_size = struct.unpack_from("<QQ", data, sh_sym + 0x18)
    str_link, _, _, sym_entsize = struct.unpack_from("<IIQQ", data, sh_sym + 0x28)
    sh_str = e_shoff + str_link * e_shentsize
    str_off, str_size = struct.unpack_from("<QQ", data, sh_str + 0x18)

    new_syms = bytearray()
    new_strs = bytearray()
    relas_by_sec = {}
    next_sym_idx = sym_size // sym_entsize

    for old_name, new_name in redirects.items():
        if old_name not in sym_entries:
            continue
        _, target_sec, target_val = sym_entries[old_name]
        name_off = str_size + len(new_strs)
        new_strs.extend(new_name.encode("utf-8") + b"\x00")
        # STB_GLOBAL (1) << 4 | STT_FUNC (2) = 0x12
        new_syms.extend(struct.pack("<IBBHQQ", name_off, 0x12, 0, 0, 0, 0))
        # R_AARCH64_JUMP26 = 283
        relas_by_sec.setdefault(target_sec, []).append(struct.pack("<QQq", target_val, (next_sym_idx << 32) | 283, 0))
        next_sym_idx += 1

    # Append strings
    ins_str = str_off + str_size
    data[ins_str:ins_str] = new_strs
    struct.pack_into("<Q", data, sh_str + 0x18, str_off)
    struct.pack_into("<Q", data, sh_str + 0x20, str_size + len(new_strs))
    if e_shoff >= ins_str:
        e_shoff += len(new_strs)
    for k in range(e_shnum):
        s_k = e_shoff + k * e_shentsize
        o_k, = struct.unpack_from("<Q", data, s_k + 0x18)
        if k != str_link and o_k >= ins_str:
            struct.pack_into("<Q", data, s_k + 0x18, o_k + len(new_strs))

    # Append symbols
    sh_sym = e_shoff + symtab_idx * e_shentsize
    sym_off, sym_size = struct.unpack_from("<QQ", data, sh_sym + 0x18)
    ins_sym = sym_off + sym_size
    data[ins_sym:ins_sym] = new_syms
    struct.pack_into("<Q", data, sh_sym + 0x20, sym_size + len(new_syms))
    if e_shoff >= ins_sym:
        e_shoff += len(new_syms)
file(WRITE "${GEN_LD_PY}" [=[
import shutil, struct, subprocess, sys

nm, objcopy, src, dst, ld = sys.argv[1:6]
out = subprocess.check_output([nm, '-g', src], text=True)
syms = [(int(p[0], 16), p[2]) for line in out.splitlines() if len(p := line.split()) == 3 and p[1] == 'A']
abs_names = {name for _, name in syms}

all_syms = subprocess.check_output([nm, src], text=True).splitlines()
r_sym = next((p[2] for line in all_syms if len(p := line.split()) == 3 and (p[2] == "R" or p[2].startswith("R."))), None)

cmd = [objcopy, "--weaken", "--strip-symbol=SDL_main", "--globalize-symbol=eggmanrobo_land", "--globalize-symbol=F"]
if r_sym:
    cmd.append(f"--globalize-symbol={r_sym}")
subprocess.check_call(cmd + [src, dst])

with open(ld, "w") as out_f:
    out_f.write("PROVIDE(eggmanrobo_land = 0);\n")
    if r_sym and r_sym != "R":
        out_f.write(f"R = {r_sym};\n")
    for addr, sym in syms:
        out_f.write(f"{sym} = {hex(addr)};\n")

data = bytearray(open(dst, "rb").read())
e_shoff, = struct.unpack_from("<Q", data, 0x28)
e_shentsize, e_shnum = struct.unpack_from("<HH", data, 0x3A)

for i in range(e_shnum):
    sh = e_shoff + i * e_shentsize
    sh_type, = struct.unpack_from("<I", data, sh + 0x04)
    if sh_type == 2:
        sh_offset, sh_size = struct.unpack_from("<QQ", data, sh + 0x18)
        sh_link, _, _, sh_entsize = struct.unpack_from("<IIQQ", data, sh + 0x28)
        str_off, = struct.unpack_from("<Q", data, e_shoff + sh_link * e_shentsize + 0x18)
        for off in range(sh_offset, sh_offset + sh_size, sh_entsize):
            st_name, st_info, st_other, st_shndx, st_value, st_size = struct.unpack_from("<IBBHQQ", data, off)
            end = data.find(b"\x00", str_off + st_name)
            name = data[str_off + st_name:end].decode("utf-8", "replace")
            if st_shndx == 0xFFF1 and name in abs_names:
                struct.pack_into("<HQ", data, off + 6, 0, 0)
            elif st_shndx != 0 and (st_info & 0xF) != 3 and name not in ("SDL_main", "F", r_sym):
                data[off + 5] = (st_other & ~0x3) | 2

open(dst, "wb").write(data)
]=])

execute_process(COMMAND python3 "${GEN_LD_PY}" "${CMAKE_NM}" "${CMAKE_OBJCOPY}" "${NATIVE_OUT}/sa1_game.o" "${WEAK_OBJ}" "${ABS_LD}" COMMAND_ERROR_IS_FATAL ANY)

add_library(sa1_engine SHARED
    ${ENGINE_CPP_FILES}
    "${REPO_ROOT}/engine/native/runner.c"
    "${REPO_ROOT}/engine/native/loads.c"
    "${REPO_ROOT}/engine/native/symbols.c"
    "${REPO_ROOT}/engine/native/threads.c"
    "${WEAK_OBJ}"
)

target_compile_options(sa1_engine PRIVATE
    -fno-exceptions
    -fno-rtti
    -O2
)

target_include_directories(sa1_engine PRIVATE
    "${REPO_ROOT}/engine/native"
    "${REPO_ROOT}/engine/include"
    "${REPO_ROOT}/engine/runtime"
    "${REPO_ROOT}/engine/sa1"
    "${REPO_ROOT}/engine/pc"
    "${REPO_ROOT}/tools/vulkan/include"
    "${REPO_ROOT}/build/engine/replay"
)

target_compile_definitions(sa1_engine PRIVATE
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

target_link_options(sa1_engine PRIVATE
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
    -Wl,--wrap=native_jsr
    -Wl,--wrap=save_peek
    ${ALIAS_FLAGS}
)

target_link_libraries(sa1_engine PRIVATE
    SDL3::SDL3
    vulkan
    android
    log
    dl
    m
)

add_library(main SHARED
    "${CMAKE_CURRENT_SOURCE_DIR}/loader.c"
)

target_link_libraries(main PRIVATE
    SDL3::SDL3
    dl
    log
)

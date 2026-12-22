"""Build the pixel-identical C++ LVGL 9.6 WebAssembly single-file offline simulator.

Modes:
  python tools/build_wasm_sim.py --out .tmp/pages-sim/simulator.html
      Uses Emscripten (emcc/em++) to emit a 100%-offline single-file HTML simulator.

  python tools/build_wasm_sim.py --host-check
      Compiles src/main_wasm.cpp + watch_state.cpp + watch_face.cpp against local
      LVGL 9.6 objects using host gcc/g++ (-DLV_USE_SDL=0) and runs a smoke test.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "tools" / "wasm_simulator_template.html"
PLACEHOLDER = "/*__WASM_SIM_JS__*/"


def _find_lib(name: str, explicit: Path | None) -> Path:
    if explicit is not None:
        if not explicit.is_dir():
            raise FileNotFoundError(f"Library directory not found: {explicit}")
        return explicit.resolve()
    cand = ROOT / ".pio" / "libdeps" / "native" / name
    if cand.is_dir():
        return cand.resolve()
    raise FileNotFoundError(
        f"Missing .pio/libdeps/native/{name}. Run `pio pkg install -e native` first."
    )


def _lvgl_c_sources(lvgl_dir: Path) -> list[Path]:
    src_root = lvgl_dir / "src"
    files: list[Path] = []
    for p in sorted(src_root.rglob("*.c")):
        rel = p.relative_to(src_root).as_posix()
        # Exclude desktop/hardware display & OS drivers not needed for software canvas WASM.
        if any(
            rel.startswith(prefix)
            for prefix in (
                "drivers/sdl/",
                "drivers/x11/",
                "drivers/wayland/",
                "drivers/evdev/",
                "drivers/windows/",
                "drivers/qnx/",
                "drivers/glfw/",
                "drivers/libinput/",
                "drivers/display/",
                "drivers/nuttx/",
                "drivers/uefi/",
                "drivers/opengles/",
                "others/vg_lite_tvg/",
                "libs/thorvg/",
            )
        ):
            continue
        files.append(p)
    return files


def _run_host_check(lvgl_dir: Path, ajson_dir: Path) -> int:
    gxx = shutil.which("g++")
    gcc = shutil.which("gcc")
    if not gxx or not gcc:
        print("Host g++/gcc not found on PATH.", file=sys.stderr)
        return 1

    work = ROOT / ".tmp" / "wasm-host-check"
    obj_dir = work / "obj"
    obj_dir.mkdir(parents=True, exist_ok=True)
    native_build = ROOT / ".pio" / "build" / "native"
    lvgl_libs = sorted(native_build.rglob("liblvgl.a")) if native_build.is_dir() else []
    lib_lvgl = lvgl_libs[0] if lvgl_libs else (native_build / "liblvgl.a")

    includes = [
        f"-I{ROOT / 'include'}",
        f"-I{ROOT / 'include' / 'native'}",
        f"-I{ROOT / 'src'}",
        f"-I{lvgl_dir}",
        f"-I{lvgl_dir / 'src'}",
        f"-I{ajson_dir / 'src'}",
    ]
    common_flags = ["-DLV_CONF_INCLUDE_SIMPLE", "-DLV_USE_SDL=0", "-O1", *includes]

    cpp_objs: list[Path] = []
    for src in (
        ROOT / "src" / "main_wasm.cpp",
        ROOT / "src" / "watch" / "watch_state.cpp",
        ROOT / "src" / "ui" / "watch_face.cpp",
    ):
        out = obj_dir / (src.stem + ".o")
        cmd = [gxx, "-std=gnu++17", *common_flags, "-c", str(src), "-o", str(out)]
        subprocess.run(cmd, check=True)
        cpp_objs.append(out)

    harness_cpp = work / "smoke.cpp"
    harness_cpp.write_text(
        """
#include <cstdint>
#include <cstdio>
extern "C" {
int sim_init();
uint8_t* sim_fb_ptr();
int sim_fb_size();
void sim_tick(uint32_t dt_ms);
void sim_btn_a();
void sim_btn_b_short();
void sim_btn_b_hold();
void sim_tap(int x, int y);
void sim_toggle_el();
void sim_toggle_aod();
void sim_flick_lap();
void sim_seg_test();
void sim_set_clock(int y, int m, int d, int wd, int hh, int mm, int ss);
void sim_set_city(const char* city);
void sim_set_alarm(int en, int hh, int mm);
}
int main() {
    if (!sim_init()) { std::fprintf(stderr, "sim_init failed\\n"); return 1; }
    sim_set_clock(2026, 12, 22, 2, 14, 30, 0);
    sim_set_city("LISBON");
    sim_set_alarm(1, 7, 15);
    sim_tick(50);
    sim_btn_a(); sim_tick(20);
    sim_btn_a(); sim_tick(20);
    sim_btn_b_short(); sim_tick(60);
    sim_flick_lap(); sim_tick(20);
    sim_btn_b_hold(); sim_tick(20);
    sim_toggle_el(); sim_tick(20);
    sim_toggle_aod(); sim_tick(20);
    sim_toggle_aod(); sim_tick(20);
    sim_seg_test(); sim_tick(20);
    sim_tap(234, 180); sim_tick(20);
    const int n = sim_fb_size();
    const uint8_t* fb = sim_fb_ptr();
    int non_black = 0;
    for (int i = 0; i < n * n; ++i) {
        if (fb[i * 4] || fb[i * 4 + 1] || fb[i * 4 + 2]) ++non_black;
    }
    std::printf("[OK] WASM host-check: %dx%d non_black_px=%d\\n", n, n, non_black);
    return non_black > 1000 ? 0 : 2;
}
""".lstrip(),
        encoding="utf-8",
    )
    smoke_obj = obj_dir / "smoke.o"
    subprocess.run([gxx, "-std=gnu++17", *common_flags, "-c", str(harness_cpp), "-o", str(smoke_obj)], check=True)

    link_inputs = [str(smoke_obj), *(str(o) for o in cpp_objs)]
    if lib_lvgl.is_file():
        link_inputs.append(str(lib_lvgl))
    else:
        for csrc in _lvgl_c_sources(lvgl_dir):
            key = hashlib.sha1(str(csrc).encode("utf-8")).hexdigest()[:10]
            cobj = obj_dir / f"lv_{key}.o"
            if not cobj.is_file():
                subprocess.run([gcc, *common_flags, "-c", str(csrc), "-o", str(cobj)], check=True)
            link_inputs.append(str(cobj))

    exe = work / ("smoke.exe" if sys.platform == "win32" else "smoke")
    subprocess.run([gxx, *link_inputs, "-lm", "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
    return 0


def _build_wasm(out_path: Path, lvgl_dir: Path, ajson_dir: Path) -> int:
    emcc = shutil.which("emcc")
    emxx = shutil.which("em++")
    if not emcc or not emxx:
        print(
            "Emscripten (emcc/em++) not found. Install emsdk or run in CI, "
            "or run with --host-check locally.",
            file=sys.stderr,
        )
        return 1

    cache_dir = ROOT / ".tmp" / "wasm-obj"
    cache_dir.mkdir(parents=True, exist_ok=True)
    includes = [
        f"-I{ROOT / 'include'}",
        f"-I{ROOT / 'include' / 'native'}",
        f"-I{ROOT / 'src'}",
        f"-I{lvgl_dir}",
        f"-I{lvgl_dir / 'src'}",
        f"-I{ajson_dir / 'src'}",
    ]
    common_flags = ["-DLV_CONF_INCLUDE_SIMPLE", "-DLV_USE_SDL=0", "-O2", *includes]

    objs: list[Path] = []
    to_compile: list[tuple[Path, Path]] = []
    for csrc in _lvgl_c_sources(lvgl_dir):
        key = hashlib.sha1(csrc.relative_to(lvgl_dir).as_posix().encode("utf-8")).hexdigest()[:12]
        obj = cache_dir / f"lv_{key}.o"
        objs.append(obj)
        if not obj.is_file() or obj.stat().st_mtime < csrc.stat().st_mtime:
            to_compile.append((csrc, obj))

    if to_compile:
        workers = max(1, min(8, os.cpu_count() or 2))

        def _compile_one(item: tuple[Path, Path]) -> None:
            csrc, obj = item
            subprocess.run([emcc, *common_flags, "-c", str(csrc), "-o", str(obj)], check=True)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(_compile_one, to_compile))

    for src in (
        ROOT / "src" / "main_wasm.cpp",
        ROOT / "src" / "watch" / "watch_state.cpp",
        ROOT / "src" / "ui" / "watch_face.cpp",
    ):
        obj = cache_dir / f"{src.stem}.o"
        subprocess.run([emxx, "-std=gnu++17", *common_flags, "-c", str(src), "-o", str(obj)], check=True)
        objs.append(obj)

    js_bundle = cache_dir / "casio_wasm_sim.js"
    exported = [
        "_sim_init",
        "_sim_fb_ptr",
        "_sim_fb_size",
        "_sim_tick",
        "_sim_btn_a",
        "_sim_btn_b_short",
        "_sim_btn_b_hold",
        "_sim_tap",
        "_sim_toggle_el",
        "_sim_toggle_aod",
        "_sim_flick_lap",
        "_sim_seg_test",
        "_sim_set_clock",
        "_sim_set_city",
        "_sim_set_alarm",
    ]
    link_cmd = [
        emxx,
        "-O2",
        *(str(o) for o in objs),
        "-sSINGLE_FILE=1",
        "-sMODULARIZE=1",
        "-sEXPORT_NAME=CasioWasmSim",
        "-sALLOW_MEMORY_GROWTH=1",
        "-sINITIAL_MEMORY=16777216",
        "-sEXPORTED_RUNTIME_METHODS=['HEAPU8']",
        f"-sEXPORTED_FUNCTIONS={exported!r}".replace(" ", ""),
        "-o",
        str(js_bundle),
    ]
    subprocess.run(link_cmd, check=True)

    template_text = TEMPLATE.read_text(encoding="utf-8")
    if PLACEHOLDER not in template_text:
        raise ValueError(f"Missing placeholder {PLACEHOLDER} in {TEMPLATE}")
    js_text = js_bundle.read_text(encoding="utf-8")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(template_text.replace(PLACEHOLDER, js_text, 1), encoding="utf-8")
    print(f"[OK] Built offline WASM simulator: {out_path} ({out_path.stat().st_size} bytes)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / ".tmp" / "pages-sim" / "simulator.html")
    parser.add_argument("--lvgl-dir", type=Path, default=None)
    parser.add_argument("--arduinojson-dir", type=Path, default=None)
    parser.add_argument("--host-check", action="store_true")
    args = parser.parse_args(argv)
    lvgl_dir = _find_lib("lvgl", args.lvgl_dir)
    ajson_dir = _find_lib("ArduinoJson", args.arduinojson_dir)
    if args.host_check:
        return _run_host_check(lvgl_dir, ajson_dir)
    return _build_wasm(args.out.resolve(), lvgl_dir, ajson_dir)


if __name__ == "__main__":
    raise SystemExit(main())

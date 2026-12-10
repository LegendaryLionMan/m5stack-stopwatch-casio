import shlex
import subprocess

Import("env")

try:
    flags = subprocess.check_output(
        ["pkg-config", "--cflags", "--libs", "sdl2"], text=True
    )
except (OSError, subprocess.CalledProcessError) as error:
    raise RuntimeError("The native LVGL preview requires pkg-config and SDL2 development files") from error

# The preview owns main() and can run without a desktop window during replay.
launcher_flags = {"-lmingw32", "-lSDL2main", "-mwindows"}
env.MergeFlags([flag for flag in shlex.split(flags) if flag not in launcher_flags])

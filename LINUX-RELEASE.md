# Linux nightly: choose one math library

Extract the **x86** (x86-64) or **arm** (AArch64) archive into a fresh directory.
These are native Debian trixie/glibc builds using the supplied Clang 23.1.7
drivers' default ISAs, not generic CPU builds. Move `openlibm-build/` as a unit,
preserving symlinks. Run examples there with system headers and a clean search
path (no stale libraries, preloads or pkg-config overrides). Use `-fno-builtin`
when you need actual calls.

**Choose one route.** Never combine both `-L` directories. Keep `lib64/` out of
link and runtime searches (including RPATH, RUNPATH and `LD_LIBRARY_PATH`) for
routes 1 and 2. Never put `libm.so.6` in `lib/`: it would capture the script's
system fallback. Neither route is intended for fully static `-static` builds.

## 1. On-demand static math + system libm (recommended)

`lib/libopenlibm.a` holds individual OpenLibm objects. Link it after callers,
then use system `-lm` for the floating-point environment and missing extensions.
`lib/pkgconfig/openlibm-host.pc` supplies that same relocatable pair with or
without `--static`. Put the entire expansion **after** callers; do not add `-L`.

```sh
L="$PWD/lib"
cc main.o "$L/libopenlibm.a" -lm -o app
# Or, with a space-free prefix:
cc main.o $(PKG_CONFIG_LIBDIR="$L/pkgconfig" pkg-config --static --libs openlibm-host) -o app
```

For CMake use a `STATIC IMPORTED` target with absolute `IMPORTED_LOCATION`
and `INTERFACE_LINK_LIBRARIES m`. `FindPkgConfig` can move the archive ahead
of objects, silently selecting system math instead.

`lib/libm.a -> libopenlibm.a` is a static-mode alias, not an environment
provider. If required, use `cc main.o -L"$L" -Wl,-Bstatic -lm -Wl,-Bdynamic
-l:libm.so.6 -o app`; a second `-lm` would select the script below.

## 2. Single-object math for the final executable

`lib/libm.so` is a GNU linker script, **not ELF**. `-L"$L" -lm` includes
`lib/openlibm_all.o` (premerged PIC math, private helpers localized) and falls
back to system `libm.so.6` for `signgam`, fenv and extensions such as `exp10`.
Use it **once**, not in plugins or with the archive: repeated `-lm` can give
duplicate definitions. To expose math to normally linked plugins:

```sh
L="$PWD/lib"
cc main.o -L"$L" -Wl,--dynamic-list="$L/libopenlibm.syms" -lm -o app
```

`lib/libopenlibm.syms` selects public math exports. `lib/libopenlibm.map` is an
optional version script hiding other definitions, including application APIs.
Do not hide the original archive's `signgam` in a whole-archive plugin host:
plugins could read a different value after `lgamma`. Inspect `readelf -W --dyn-syms app`;
explicit version lookups and deep binding can bypass interposition.

## 3. Experimental hybrid shared library only

`lib64/libm.so -> libm.so.6` selects the hybrid at link time. The real ELF
`lib64/libm.so.6` includes glibc fenv but **only a subset** of glibc's symbols
(see `hybrid/relink/abi.tsv`). Historical `gamma()` and `signgam` are now
provided. Missing symbols can still prevent startup. Never replace system
libraries or register this directory with the loader. Its SONAME alone does not
select this copy at runtime. Load it explicitly for one process at a time:

```sh
H="$PWD/lib64"
loader=/lib64/ld-linux-x86-64.so.2   # AArch64: /lib/ld-linux-aarch64.so.1
# For an existing dynamically linked program, skip the link step.
cc main.o -L"$H" -lm -o app
LD_BIND_NOW=1 "$loader" --library-path "$H" ./app
```

## Behavior and redistribution

Matching symbols do not imply identical behavior. In the same plugin,
`sqrt(-1)` returned NaN and raised `FE_INVALID` with both implementations;
glibc set `errno` to 33 (`EDOM`), while OpenLibm left its initial zero unchanged.

The archive and merged object contain no glibc environment objects; their licenses
are unchanged (`LICENSE.md`, `NOTICES`). The hybrid includes glibc code and is
distributed under LGPL-2.1-or-later. You may modify, rebuild, relink and replace
it. See `hybrid/REBUILD.txt`, `hybrid/glibc/` (license, copyright and complete
Debian source package), `hybrid/openlibm/`, `hybrid/relink/` and the accompanying
GCC runtime notices. Keep these materials with the hybrid when redistributing it.

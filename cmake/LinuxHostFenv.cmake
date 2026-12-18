# Opt-in static kernel. Keep the legacy flags, headers and install rules out.
if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux" OR BUILD_SHARED_LIBS OR
   NOT OPENLIBM_ARCH_FOLDER MATCHES "^(amd64|aarch64)$" OR NOT LONG_DOUBLE_NOT_DOUBLE)
    message(FATAL_ERROR "Need Linux amd64/aarch64, BUILD_SHARED_LIBS=OFF and a distinct long double")
endif()
if(NOT CMAKE_C_COMPILER_ID MATCHES "^(GNU|Clang)$")
    message(FATAL_ERROR "The Linux host-fenv profile requires GCC or Clang")
endif()

# Reject application flags that cannot safely be undone by target options.
get_directory_property(kernel_flags COMPILE_OPTIONS)
foreach(lang C ASM)
    list(APPEND kernel_flags "${CMAKE_${lang}_FLAGS}")
    foreach(config IN LISTS CMAKE_BUILD_TYPE CMAKE_CONFIGURATION_TYPES)
        string(TOUPPER "${config}" config)
        list(APPEND kernel_flags "${CMAKE_${lang}_FLAGS_${config}}")
    endforeach()
endforeach()
if(kernel_flags MATCHES "-Ofast|-f(fast-math|unsafe-math|finite-math-only|no-signed-zeros|no-rounding-math|no-math-errno)" OR
   kernel_flags MATCHES "-f(associative-math|reciprocal-math|no-trapping-math|fp-model=fast|denormal-fp-math)" OR
   kernel_flags MATCHES "-f(lto|profile-|auto-profile|graphite|loop-nest-optimize)|-m(daz-ftz|llvm)|-polly|GRAPHITE|OPENLIBM_" OR
   NOT "$ENV{CPATH}$ENV{C_INCLUDE_PATH}" STREQUAL "")
    message(FATAL_ERROR "Use clean kernel flags and unset CPATH/C_INCLUDE_PATH for the host-fenv profile")
endif()

set(kernel_options -std=c99 -Wall -Werror=implicit-function-declaration
    -fno-builtin -fno-fast-math -frounding-math -fmath-errno -ffp-contract=off -fno-lto)
if(CMAKE_C_COMPILER_ID STREQUAL "Clang")
    list(APPEND kernel_options -fno-strict-aliasing -ffp-exception-behavior=strict)
else()
    list(APPEND kernel_options -fno-gnu89-inline)
endif()
if(OPENLIBM_ARCH_FOLDER STREQUAL "amd64")
    set(kernel_arch __x86_64__)
    set(kernel_mantissa 64)
    set(kernel_precision ld80)
else()
    set(kernel_arch __aarch64__)
    set(kernel_mantissa 113)
    set(kernel_precision ld128)
endif()

# Never put the source include/ on the search path: its fenv.h would
# redirect the system include back to openlibm_fenv.h.
set(kernel_headers "${CMAKE_CURRENT_BINARY_DIR}/kernel-headers")
foreach(header openlibm_defs.h openlibm_math.h openlibm_complex.h openlibm_fenv.h openlibm.h)
    configure_file("include/${header}" "${kernel_headers}/${header}" COPYONLY)
endforeach()
set(kernel_includes "${kernel_headers}" "${PROJECT_SRC}" "${PROJECT_SRC}/${OPENLIBM_ARCH_FOLDER}"
    "${PROJECT_SRC}/src" "${PROJECT_SRC}/${kernel_precision}")

# Compile, never run, with the target headers. A cross compiler can find
# glibc's features.h but silently pick up the build machine's bits/fenv.h.
include(CMakePushCheckState)
function(check_kernel_abi config)
    cmake_push_check_state(RESET)
    set(CMAKE_TRY_COMPILE_CONFIGURATION "${config}")
    set(CMAKE_REQUIRED_INCLUDES ${kernel_includes})
    set(CMAKE_REQUIRED_DEFINITIONS -DOPENLIBM_USE_HOST_FENV_H -DOPENLIBM_STATIC_LIB -D__BSD_VISIBLE)
    string(JOIN " " CMAKE_REQUIRED_FLAGS -Werror ${kernel_options})
    unset(OPENLIBM_HOST_ABI_OK CACHE)
    check_c_source_compiles("
#include <features.h>
#include <float.h>
#include <openlibm_fenv.h>
#include <openlibm_math.h>
#if !defined(__linux__) || !defined(__GLIBC__) || !defined(${kernel_arch}) || !defined(__LP64__)
#error wrong target ABI
#endif
#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__ || LDBL_MANT_DIG != ${kernel_mantissa} || LDBL_MAX_EXP != 16384
#error wrong long double layout
#endif
#if !defined(OLM_LONG_DOUBLE) || defined(OPENLIBM_FENV_COMPAT_H) || defined(OPENLIBM_USE_HOST_COMPLEX_H)
#error wrong kernel headers
#endif
#if defined(__x86_64__)
_Static_assert(sizeof(fenv_t) == 32 && sizeof(fexcept_t) == 2 && FE_ALL_EXCEPT == 0x3d &&
               FE_DOWNWARD == 0x400 && FE_UPWARD == 0x800, \"wrong amd64 fenv ABI\");
#else
_Static_assert(sizeof(fenv_t) == 8 && sizeof(fexcept_t) == 4 && FE_ALL_EXCEPT == 0x1f &&
               FE_DOWNWARD == 0x800000 && FE_UPWARD == 0x400000, \"wrong arm64 fenv ABI\");
#endif
int main(void) { const fenv_t *env = FE_DFL_ENV; return !env; }
" OPENLIBM_HOST_ABI_OK)
    cmake_pop_check_state()
    if(NOT OPENLIBM_HOST_ABI_OK)
        message(FATAL_ERROR "Need target glibc fenv headers, strict FP support and ${kernel_arch} ${kernel_precision} ABI (${config})")
    endif()
endfunction()

set_target_properties(openlibm PROPERTIES POSITION_INDEPENDENT_CODE ON INTERPROCEDURAL_OPTIMIZATION OFF)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
    check_kernel_abi("")
endif()
foreach(config IN LISTS CMAKE_BUILD_TYPE CMAKE_CONFIGURATION_TYPES)
    check_kernel_abi("${config}")
    string(TOUPPER "${config}" config)
    set_property(TARGET openlibm PROPERTY INTERPROCEDURAL_OPTIMIZATION_${config} OFF)
endforeach()
# Nightly only: keep both -mllvm prefixes together through CMake option
# de-duplication, outside the ABI probes and all global/compiler link flags.
if(OPENLIBM_NIGHTLY_AIREGEVT)
    if(NOT CMAKE_C_COMPILER_ID STREQUAL "Clang")
        message(FATAL_ERROR "Nightly AIRegEvt requires Clang")
    endif()
    list(APPEND kernel_options "SHELL:-mllvm --regalloc-enable-advisor=release -mllvm --enable-local-reassign=true")
endif()
target_compile_options(openlibm PRIVATE "$<$<COMPILE_LANGUAGE:C>:${kernel_options}>")
target_compile_definitions(openlibm PRIVATE __BSD_VISIBLE OPENLIBM_USE_HOST_FENV_H OPENLIBM_STATIC_LIB
    OPENLIBM_FIX_NEXT_FAMILY "$<$<COMPILE_LANGUAGE:ASM>:ASSEMBLER>")
target_include_directories(openlibm PRIVATE ${kernel_includes})
target_link_libraries(openlibm INTERFACE m)

if(CMAKE_SKIP_INSTALL_RULES)
    return()
endif()
if(IS_ABSOLUTE "${CMAKE_INSTALL_LIBDIR}" OR CMAKE_INSTALL_LIBDIR MATCHES "(^|/)[.][.](/|$)")
    message(FATAL_ERROR "Use a relative CMAKE_INSTALL_LIBDIR inside the installation prefix")
endif()
file(RELATIVE_PATH pc_to_prefix "/${CMAKE_INSTALL_LIBDIR}/pkgconfig" "/")
configure_file(cmake/openlibm-host.pc.in openlibm-host.pc @ONLY)
install(TARGETS openlibm ARCHIVE DESTINATION "${CMAKE_INSTALL_LIBDIR}")
install(FILES "${CMAKE_CURRENT_BINARY_DIR}/openlibm-host.pc" DESTINATION "${CMAKE_INSTALL_LIBDIR}/pkgconfig")

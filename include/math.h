/*
 * Portable, glibc-compatible <math.h> for OpenLibm.
 *
 * Lets programs written against glibc's <math.h> compile against OpenLibm
 * by forwarding to the OpenLibm math declarations.  It is installed
 * alongside the openlibm_* headers so a translation unit can simply
 * `#include <math.h>` once the OpenLibm include directory is on the path.
 */
#ifndef OPENLIBM_MATH_COMPAT_H
#define OPENLIBM_MATH_COMPAT_H

/*
 * Translate glibc feature-test macros to the BSD-style visibility macros
 * used by the openlibm_* headers.  glibc derives these from <features.h>;
 * OpenLibm is standalone, so the equivalent mapping is performed here.
 * Existing definitions (e.g. from a platform <sys/cdefs.h>) are preserved.
 */
#ifndef __BSD_VISIBLE
#if defined(_GNU_SOURCE) || defined(_DEFAULT_SOURCE) || defined(_BSD_SOURCE) || \
    defined(__USE_MISC) || \
    (!defined(__STRICT_ANSI__) && !defined(_ANSI_SOURCE) && \
     !defined(_POSIX_SOURCE) && !defined(_POSIX_C_SOURCE) && \
     !defined(_XOPEN_SOURCE))
#define __BSD_VISIBLE 1
#endif
#endif

#ifndef __XSI_VISIBLE
#if defined(_GNU_SOURCE) || defined(_XOPEN_SOURCE) || defined(__USE_XOPEN)
#define __XSI_VISIBLE 700
#endif
#endif

#include <openlibm_math.h>

#endif /* !OPENLIBM_MATH_COMPAT_H */

#ifndef OPENLIBM_DEFS_H_
#define OPENLIBM_DEFS_H_

#if defined(OPENLIBM_STATIC_LIB)
# define OLM_DLLEXPORT
#elif defined(_WIN32)
# ifdef IMPORT_EXPORTS
#  define OLM_DLLEXPORT __declspec(dllimport)
# else
#  define OLM_DLLEXPORT __declspec(dllexport)
# endif
#else
#define OLM_DLLEXPORT __attribute__ ((visibility("default")))
#endif

#endif // OPENLIBM_DEFS_H_

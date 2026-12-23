/* Polyglot hot-path kernel (C ABI, ctypes-loaded like nomorals/native).
 * Semantics are defined by the Python reference in ../hotpath.py and must
 * match it exactly (parity-tested): tokens are [A-Za-z0-9_]+ runs, hashed
 * FNV-1a/64 over ASCII-lowercased bytes. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static int is_tok(unsigned char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
           (c >= '0' && c <= '9') || c == '_';
}
static unsigned char lower(unsigned char c) {
    return (c >= 'A' && c <= 'Z') ? (unsigned char)(c + 32) : c;
}

/* out[6]: tokens, unique_token_hashes, checksum(sum of token hashes, u64),
 * lines, bytes, max_token_len. Returns 0 ok, -1 alloc failure. */
int poly_scan(const char *buf, int64_t len, uint64_t *out) {
    uint64_t tokens = 0, checksum = 0, lines = 0, maxlen = 0;
    size_t cap = 1024, used = 0;
    uint64_t *set = (uint64_t *)calloc(cap, sizeof(uint64_t));
    if (!set) return -1;
    int64_t i = 0;
    while (i < len) {
        unsigned char c = (unsigned char)buf[i];
        if (c == '\n') lines++;
        if (!is_tok(c)) { i++; continue; }
        uint64_t h = 1469598103934665603ULL;
        int64_t start = i;
        while (i < len && is_tok((unsigned char)buf[i])) {
            h ^= lower((unsigned char)buf[i]);
            h *= 1099511628211ULL;
            i++;
        }
        uint64_t tlen = (uint64_t)(i - start);
        if (tlen > maxlen) maxlen = tlen;
        tokens++;
        checksum += h;
        if (h == 0) h = 1; /* 0 marks empty slot */
        if (used * 2 >= cap) { /* grow + rehash */
            size_t ncap = cap * 2;
            uint64_t *nset = (uint64_t *)calloc(ncap, sizeof(uint64_t));
            if (!nset) { free(set); return -1; }
            for (size_t j = 0; j < cap; j++) if (set[j]) {
                size_t k = (size_t)(set[j] & (ncap - 1));
                while (nset[k]) k = (k + 1) & (ncap - 1);
                nset[k] = set[j];
            }
            free(set); set = nset; cap = ncap;
        }
        size_t k = (size_t)(h & (cap - 1));
        while (set[k] && set[k] != h) k = (k + 1) & (cap - 1);
        if (!set[k]) { set[k] = h; used++; }
    }
    if (len > 0 && buf[len - 1] != '\n') lines++;
    free(set);
    out[0] = tokens; out[1] = (uint64_t)used; out[2] = checksum;
    out[3] = lines; out[4] = (uint64_t)len; out[5] = maxlen;
    return 0;
}

/* out[6]: lines, nonempty, object_lines (first non-space '{' and last
 * non-space '}'), bytes, checksum(FNV-1a/64 over all bytes), max_line_len */
int poly_jsonl_scan(const char *buf, int64_t len, uint64_t *out) {
    uint64_t lines = 0, nonempty = 0, objects = 0, maxlen = 0;
    uint64_t h = 1469598103934665603ULL;
    int64_t i = 0;
    while (i < len) {
        int64_t start = i;
        while (i < len && buf[i] != '\n') i++;
        int64_t end = i; /* exclusive, before \n */
        if (i < len) i++; /* consume \n */
        lines++;
        uint64_t llen = (uint64_t)(end - start);
        if (llen > maxlen) maxlen = llen;
        int64_t a = start, b = end - 1;
        while (a < end && (buf[a] == ' ' || buf[a] == '\t' || buf[a] == '\r')) a++;
        while (b >= start && (buf[b] == ' ' || buf[b] == '\t' || buf[b] == '\r')) b--;
        if (a < end) {
            nonempty++;
            if (buf[a] == '{' && buf[b] == '}') objects++;
        }
    }
    for (int64_t j = 0; j < len; j++) {
        h ^= (unsigned char)buf[j];
        h *= 1099511628211ULL;
    }
    out[0] = lines; out[1] = nonempty; out[2] = objects;
    out[3] = (uint64_t)len; out[4] = h; out[5] = maxlen;
    return 0;
}

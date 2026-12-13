#!/usr/bin/env python3
"""Lower 32-bit pointer fields to Uint32 + native_widen/native_narrow on AArch64."""

import json
import re
import subprocess
import sys
from pathlib import Path

REF32_DECL = """
typedef unsigned int sa_ref32_t;
static inline void *sa_widen32(sa_ref32_t r) {
    return r ? (void *)(0x1000000000ULL | (unsigned long long)r) : (void *)0;
}
static inline sa_ref32_t sa_narrow32(const void *p) {
    return p ? (sa_ref32_t)((unsigned long long)(unsigned long)p & 0xffffffffULL) : 0U;
}
"""

def parse_ast(clang_cmd, src_path):
    cmd = clang_cmd + ['-fsyntax-only', '-Xclang', '-ast-dump=json', str(src_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if not proc.stdout.strip():
        sys.exit(f"arm64_refs: clang AST dump failed for {src_path}:\n{proc.stderr}")
    return json.loads(proc.stdout)

def get_span(node, file_bytes):
    r = node.get('range', {})
    b, e = r.get('begin', {}), r.get('end', {})
    boff = b.get('offset') if 'offset' in b else b.get('expansionLoc', {}).get('offset')
    eoff = e.get('offset') if 'offset' in e else e.get('expansionLoc', {}).get('offset')
    etok = e.get('tokLen') if 'tokLen' in e else e.get('expansionLoc', {}).get('tokLen', 0)
    if boff is None or eoff is None:
        return None
    if b.get('includedFrom') or e.get('includedFrom'):
        return None
    return (boff, eoff + etok)

def collect_marked_fields(ast):
    """Find every FieldDecl whose type contains our __sa_ref32__ marker typedef."""
    fields = {}
    def walk(node):
        if not isinstance(node, dict):
            return
        if node.get('kind') == 'FieldDecl':
            qtype = node.get('type', {}).get('qualType', '')
            if 'sa_ref32_ptr' in qtype:
                fields[node['id']] = qtype
        for child in node.get('inner', []):
            walk(child)
    walk(ast)
    return fields

def lower_file(clang_cmd, i_path):
    src = Path(i_path).read_bytes()
    # Replace __sa_ref32__ markers with a pointer typedef so Clang parses normally
    text = src.decode('utf-8', errors='surrogateescape')
    header = "typedef void *sa_ref32_ptr;\n"
    # Turn marked pointer fields into normal pointers during AST parse, tagged via macro
    # Better: marks.py emits `/*REF32*/` right before the field name!
    ast = parse_ast(clang_cmd, i_path)
    marked_ids = set()

    def find_marked(node):
        if not isinstance(node, dict):
            return
        if node.get('kind') == 'FieldDecl':
            span = get_span(node, src)
            if span and b'/*REF32*/' in src[max(0, span[0] - 24):span[1]]:
                marked_ids.add(node['id'])
        for c in node.get('inner', []):
            find_marked(c)
    find_marked(ast)

    edits = []  # (start, end, replacement)

    def walk(node, is_lvalue_write=False, is_addrof=False):
        if not isinstance(node, dict):
            return
        kind = node.get('kind')

        # 1. Rewrite marked FieldDecl declarations to `sa_ref32_t name;`
        if kind == 'FieldDecl' and node['id'] in marked_ids:
            span = get_span(node, src)
            if span:
                name = node.get('name', '')
                qtype = node.get('type', {}).get('qualType', '')
                arr = qtype[qtype.index('['):] if '[' in qtype else ''
                edits.append((span[0], span[1], f"sa_ref32_t {name}{arr}"))
            return

        # 2. Handle assignments `lhs = rhs` where lhs is a marked MemberExpr
        if kind == 'BinaryOperator' and node.get('opcode') == '=':
            lhs, rhs = node.get('inner', [None, None])
            if lhs and lhs.get('kind') == 'MemberExpr' and lhs.get('referencedDecl', {}).get('id') in marked_ids:
                walk(lhs, is_lvalue_write=True)
                rspan = get_span(rhs, src)
                if rspan:
                    rtext = src[rspan[0]:rspan[1]].decode('utf-8', errors='surrogateescape')
                    edits.append((rspan[0], rspan[1], f"sa_narrow32((const void *)({rtext}))"))
                walk(rhs, is_lvalue_write=False)
                return

        # 3. Handle reads of marked MemberExpr (wrapped in ImplicitCastExpr LValueToRValue)
        if kind == 'ImplicitCastExpr' and node.get('castKind') == 'LValueToRValue':
            inner = node.get('inner', [None])[0]
            if inner and inner.get('kind') == 'MemberExpr' and inner.get('referencedDecl', {}).get('id') in marked_ids:
                span = get_span(node, src)
                if span:
                    orig = src[span[0]:span[1]].decode('utf-8', errors='surrogateescape')
                    qtype = inner.get('type', {}).get('qualType', 'void *')
                    edits.append((span[0], span[1], f"(({qtype})sa_widen32({orig}))"))
                walk(inner, is_lvalue_write=True)
                return

        for child in node.get('inner', []):
            walk(child, is_lvalue_write=False)

    walk(ast)

    # Apply non-overlapping innermost-first edits
    edits.sort(key=lambda e: (e[0], -(e[1] - e[0])))
    filtered = []
    last_end = -1
    for s, e, rep in edits:
        if s >= last_end:
            filtered.append((s, e, rep))
            last_end = e

    out = bytearray()
    pos = 0
    for s, e, rep in filtered:
        out.extend(src[pos:s])
        out.extend(rep.encode('utf-8', errors='surrogateescape'))
        pos = e
    out.extend(src[pos:])

    final_text = REF32_DECL + out.decode('utf-8', errors='surrogateescape')
    Path(i_path).write_text(final_text, encoding='utf-8', errors='surrogateescape')

if __name__ == '__main__':
    sep = sys.argv.index('--')
    clang_cmd = sys.argv[1:sep]
    i_path = sys.argv[sep + 1]
    lower_file(clang_cmd, i_path)

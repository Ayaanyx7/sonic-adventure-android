#!/usr/bin/env python3
"""Lower 32-bit pointer fields to sa_ref32_t + sa_widen32/sa_narrow32 on AArch64."""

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

def loc_offset(loc, is_end=False, prefer_spelling=False):
    while isinstance(loc, dict) and ('expansionLoc' in loc or 'spellingLoc' in loc):
        if prefer_spelling:
            loc = loc.get('spellingLoc') or loc.get('expansionLoc')
        else:
            loc = loc.get('expansionLoc') or loc.get('spellingLoc')
    if not isinstance(loc, dict) or 'offset' not in loc:
        return None
    return loc['offset'] + (loc.get('tokLen', 0) if is_end else 0)

def get_span(node, prefer_spelling=False):
    r = node.get('range', {})
    boff = loc_offset(r.get('begin'), False, prefer_spelling)
    eoff = loc_offset(r.get('end'), True, prefer_spelling)
    if boff is None or eoff is None or boff > eoff:
        return None
    return (boff, eoff)

def unwrap(node):
    while isinstance(node, dict) and node.get('kind') in ('ParenExpr', 'ImplicitCastExpr'):
        inner = node.get('inner')
        if not inner:
            break
        node = inner[0]
    return node

def record_tag(qtype):
    m = re.search(r'\b(?:struct|union)\s+(\w+)', qtype)
    return m.group(1) if m else ''

def is_marked_member(node, marked_fields, marked_ids):
    if not isinstance(node, dict) or node.get('kind') != 'MemberExpr':
        return False
    if node.get('referencedDecl', {}).get('id') in marked_ids:
        return True
    fname = node.get('name', '')
    base = node.get('inner', [None])[0]
    btype = base.get('type', {}).get('qualType', '') if isinstance(base, dict) else ''
    tag = record_tag(btype)
    return bool(tag) and (tag, fname) in marked_fields

def is_marked_lvalue(node, marked_fields, marked_ids):
    u = unwrap(node)
    if not isinstance(u, dict):
        return None
    if is_marked_member(u, marked_fields, marked_ids):
        return u.get('type', {}).get('qualType', 'void *')
    if u.get('kind') == 'ArraySubscriptExpr':
        children = u.get('inner', [])
        if children and is_marked_member(unwrap(children[0]), marked_fields, marked_ids):
            return u.get('type', {}).get('qualType', 'void *')
    return None

def lower_file(clang_cmd, i_path):
    src = Path(i_path).read_bytes()
    ast = parse_ast(clang_cmd, i_path)
    marked_ids = set()
    marked_fields = set()

    def find_marked(node, current_record=''):
        if not isinstance(node, dict):
            return
        kind = node.get('kind')
        if kind == 'RecordDecl':
            current_record = node.get('name', '')
        elif kind == 'FieldDecl':
            span = get_span(node)
            if span and b'/*REF32*/' in src[span[0]:span[1]]:
                marked_ids.add(node['id'])
                if current_record:
                    marked_fields.add((current_record, node.get('name', '')))
        for c in node.get('inner', []):
            find_marked(c, current_record)
    find_marked(ast)

    # Store edits keyed by (start, end) so nested edits compose cleanly!
    edits = {}

    def walk(node, skip_this_lvalue=False):
        if not isinstance(node, dict):
            return
        kind = node.get('kind')

        # 1. Rewrite marked FieldDecl declarations to `sa_ref32_t name;`
        if kind == 'FieldDecl' and node['id'] in marked_ids:
            span = get_span(node)
            if span:
                name = node.get('name', '')
                qtype = node.get('type', {}).get('qualType', '')
                arr = qtype[qtype.index('['):] if '[' in qtype else ''
                edits[span] = ('replace', f"sa_ref32_t {name}{arr}")
            return

        # 2. Handle assignments `lhs = rhs`
        if kind == 'BinaryOperator' and node.get('opcode') == '=':
            children = node.get('inner', [])
            if len(children) == 2:
                lhs, rhs = children
                if is_marked_lvalue(lhs, marked_fields, marked_ids) is not None:
                    walk(lhs, skip_this_lvalue=True)
                    rspan = get_span(rhs)
                    if rspan:
                        edits[rspan] = ('wrap', ("sa_narrow32((const void *)(", "))"))
                    walk(rhs, skip_this_lvalue=False)
                    return

        # 3. Handle reads of marked MemberExpr or element of one (LValueToRValue)
        if not skip_this_lvalue and kind == 'ImplicitCastExpr' and node.get('castKind') == 'LValueToRValue':
            children = node.get('inner', [])
            if children:
                qtype = is_marked_lvalue(children[0], marked_fields, marked_ids)
                if qtype is not None:
                    span = get_span(node)
                    if span:
                        edits[span] = ('wrap', (f"(({qtype})sa_widen32(", "))"))
                    # Still walk the base of MemberExpr (e.g. `object->model` inside `object->model->points`)!
                    u = unwrap(children[0])
                    if isinstance(u, dict) and u.get('inner'):
                        walk(u['inner'][0], skip_this_lvalue=False)
                    return

        for child in node.get('inner', []):
            walk(child, skip_this_lvalue=False)

    walk(ast)

    # Render nested wraps and replacements cleanly using a character-level event stream
    starts = {}
    ends = {}
    replaces = {}
    for (s, e), (op, val) in edits.items():
        if op == 'replace':
            replaces[s] = (e, val)
        else:
            starts.setdefault(s, []).append((e, val[0]))
            ends.setdefault(e, []).append((s, val[1]))

    # Outermost wraps open first (larger end first), close last (smaller start first)
    for s in starts:
        starts[s].sort(key=lambda x: -x[0])
    for e in ends:
        ends[e].sort(key=lambda x: -x[0])

    out = bytearray()
    i = 0
    n = len(src)
    while i <= n:
        if i in ends:
            for _, suffix in ends[i]:
                out.extend(suffix.encode('utf-8', errors='surrogateescape'))
        if i in starts:
            for _, prefix in starts[i]:
                out.extend(prefix.encode('utf-8', errors='surrogateescape'))
        if i in replaces:
            end_idx, rep = replaces[i]
            out.extend(rep.encode('utf-8', errors='surrogateescape'))
            i = end_idx
            continue
        if i < n:
            out.append(src[i])
        i += 1

    final_text = REF32_DECL + out.decode('utf-8', errors='surrogateescape')
    Path(i_path).write_text(final_text, encoding='utf-8', errors='surrogateescape')

if __name__ == '__main__':
    sep = sys.argv.index('--')
    clang_cmd = sys.argv[1:sep]
    i_path = sys.argv[sep + 1]
    lower_file(clang_cmd, i_path)

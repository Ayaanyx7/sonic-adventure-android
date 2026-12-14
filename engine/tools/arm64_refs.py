#!/usr/bin/env python3
"""Lower 32-bit pointer fields to sa_ref32_t + sa_widen32/sa_narrow32 on AArch64."""

import json
import re
import subprocess
import sys
from pathlib import Path

REF32_DECL = """
typedef unsigned int sa_ref32_t;
static inline __attribute__((unused)) void *sa_widen32(sa_ref32_t r) {
    return r ? (void *)(0x1000000000ULL | (unsigned long long)r) : (void *)0;
}
static inline __attribute__((unused)) sa_ref32_t sa_narrow32(const void *p) {
    return p ? (sa_ref32_t)((unsigned long long)(unsigned long)p & 0xffffffffULL) : 0U;
}
"""

STMT_KINDS = {
    'CompoundStmt', 'ForStmt', 'IfStmt', 'WhileStmt', 'DoStmt',
    'SwitchStmt', 'FunctionDecl', 'TranslationUnitDecl'
}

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

def record_tags(type_obj):
    if not isinstance(type_obj, dict):
        return set()
    tags = set()
    for key in ('qualType', 'desugaredQualType'):
        qt = type_obj.get(key, '')
        m = re.search(r'\b(?:struct|union)\s+(\w+)', qt)
        if m:
            tags.add(m.group(1))
        m2 = re.match(r'^\s*(?:const\s+|volatile\s+)*(\w+)\s*\*?\s*$', qt)
        if m2:
            tags.add(m2.group(1))
    return tags

def is_marked_member(node, marked_fields, marked_ids):
    if not isinstance(node, dict) or node.get('kind') != 'MemberExpr':
        return False
    ref = node.get('referencedMemberDecl') or node.get('referencedDecl')
    ref_id = ref.get('id') if isinstance(ref, dict) else ref
    if ref_id in marked_ids:
        return True
    fname = node.get('name', '')
    base = node.get('inner', [None])[0]
    if isinstance(base, dict):
        for tag in record_tags(base.get('type', {})):
            if (tag, fname) in marked_fields:
                return True
    return False

def is_marked_lvalue(node, marked_fields, marked_ids, ptr_fields, ptr_ids):
    u = unwrap(node)
    if not isinstance(u, dict):
        return None
    if is_marked_member(u, marked_fields, marked_ids):
        return u.get('type', {}).get('qualType', 'void *')
    if u.get('kind') == 'ArraySubscriptExpr':
        children = u.get('inner', [])
        if children:
            base = unwrap(children[0])
            bqt = base.get('type', {}).get('qualType', '') if isinstance(base, dict) else ''
            if is_marked_member(base, ptr_fields, ptr_ids) or ('[' in bqt and '*' in bqt and is_marked_member(base, marked_fields, marked_ids)):
                return u.get('type', {}).get('qualType', 'void *')
    if u.get('kind') == 'UnaryOperator' and u.get('opcode') == '*':
        children = u.get('inner', [])
        if children:
            base = unwrap(children[0])
            if is_marked_member(base, ptr_fields, ptr_ids):
                return 'void *'
    return None

def lower_file(clang_cmd, i_path):
    src = Path(i_path).read_bytes()
    ast = parse_ast(clang_cmd, i_path)
    marked_ids = set()
    marked_fields = set()
    ptr_to_ref32_ids = set()
    ptr_to_ref32_fields = set()
    record_id_to_fields = {}
    record_id_to_all_fields = {}
    record_name_to_id = {}
    typedef_to_record_id = {}
    record_id_to_ptr_fields = {}
    global_ctor_inits = []
    last_record_id = ''

    def find_marked(node, current_record_id='', current_record_name=''):
        nonlocal last_record_id
        if not isinstance(node, dict):
            return
        kind = node.get('kind')
        if kind == 'RecordDecl':
            current_record_id = node.get('id', '')
            current_record_name = node.get('name', '')
            if node.get('completeDefinition'):
                last_record_id = current_record_id
                if current_record_name:
                    record_name_to_id[current_record_name] = current_record_id
        elif kind == 'FieldDecl':
            span = get_span(node, prefer_spelling=True)
            qtype_decl = node.get('type', {}).get('qualType', '')
            if current_record_id:
                record_id_to_all_fields.setdefault(current_record_id, []).append((node['id'], node.get('name', '')))
            if '*' in qtype_decl and span and b'/*REF32*/' in src[span[0]:span[1]]:
                decl_bytes = src[span[0]:span[1]]
                marked_ids.add(node['id'])
                fname = node.get('name', '')
                is_ptr_to_ref = bool(re.search(rb'\*\s*/\*REF32\*/\s*\*', decl_bytes))
                if is_ptr_to_ref:
                    ptr_to_ref32_ids.add(node['id'])
                if current_record_id:
                    record_id_to_fields.setdefault(current_record_id, set()).add(fname)
                    if is_ptr_to_ref:
                        record_id_to_ptr_fields.setdefault(current_record_id, set()).add(fname)
                if current_record_name:
                    marked_fields.add((current_record_name, fname))
                    if is_ptr_to_ref:
                        ptr_to_ref32_fields.add((current_record_name, fname))
        for c in node.get('inner', []):
            find_marked(c, current_record_id, current_record_name)
        if kind == 'TypedefDecl':
            tname = node.get('name', '')
            if tname and last_record_id:
                typedef_to_record_id[tname] = last_record_id
            if tname and last_record_id in record_id_to_fields:
                for fname in record_id_to_fields[last_record_id]:
                    marked_fields.add((tname, fname))
                for fname in record_id_to_ptr_fields.get(last_record_id, ()):
                    ptr_to_ref32_fields.add((tname, fname))
            desug = node.get('type', {}).get('desugaredQualType', '')
            m = re.search(r'\b(?:struct|union)\s+(\w+)', desug)
            if m and tname:
                for (rname, fname) in list(marked_fields):
                    if rname == m.group(1):
                        marked_fields.add((tname, fname))
                for (rname, fname) in list(ptr_to_ref32_fields):
                    if rname == m.group(1):
                        ptr_to_ref32_fields.add((tname, fname))

    find_marked(ast)

    edits = []
    strip_const_spans = []

    def walk(node, skip_this_lvalue=False, in_expr=False, gvar=None, path=""):
        if not isinstance(node, dict):
            return
        kind = node.get('kind')
        child_in_expr = False if kind in STMT_KINDS else True

        if kind == 'FunctionDecl':
            for child in node.get('inner', []):
                walk(child, False, False, None, "")
            return

        if kind == 'VarDecl' and gvar is None and not in_expr:
            info = {'name': node.get('name', ''), 'span': get_span(node, prefer_spelling=True), 'mut': False}
            for child in node.get('inner', []):
                walk(child, False, True, info, "")
            if info['mut'] and info['span']:
                strip_const_spans.append(info['span'])
            return

        # 1. Rewrite marked FieldDecl declarations to `sa_ref32_t name;`
        if kind == 'FieldDecl' and node['id'] in marked_ids:
            span = get_span(node, prefer_spelling=True)
            if span:
                name = node.get('name', '')
                qtype = node.get('type', {}).get('qualType', '')
                arr = qtype[qtype.index('['):] if ('[' in qtype and not re.search(r'\(\s*\*', qtype)) else ''
                edits.append((span[0], span[1], 'replace', f"sa_ref32_t {name}{arr}"))
            return

        # 2. Handle assignments `lhs = rhs`
        if kind == 'BinaryOperator' and node.get('opcode') == '=':
            children = node.get('inner', [])
            if len(children) == 2:
                lhs, rhs = children
                ltype = is_marked_lvalue(lhs, marked_fields, marked_ids, ptr_to_ref32_fields, ptr_to_ref32_ids)
                if ltype is not None:
                    walk(lhs, True, True, gvar, path)
                    rspan = get_span(rhs)
                    if rspan:
                        edits.append((rspan[0], rspan[1], 'wrap', ("sa_narrow32((const void *)(", "))")))
                    walk(rhs, False, True, gvar, path)
                    if in_expr:
                        aspan = get_span(node)
                        if aspan:
                            edits.append((aspan[0], aspan[1], 'wrap', (f"(({ltype})sa_widen32(", "))")))
                    return

        # 3. Handle reads of marked MemberExpr (LValueToRValue)
        if not skip_this_lvalue and kind == 'ImplicitCastExpr' and node.get('castKind') == 'LValueToRValue':
            children = node.get('inner', [])
            if children:
                qtype = is_marked_lvalue(children[0], marked_fields, marked_ids, ptr_to_ref32_fields, ptr_to_ref32_ids)
                if qtype is not None:
                    u = unwrap(children[0])
                    if is_marked_member(u, ptr_to_ref32_fields, ptr_to_ref32_ids):
                        qtype = 'sa_ref32_t *'
                    span = get_span(node)
                    if span:
                        edits.append((span[0], span[1], 'wrap', (f"(({qtype})sa_widen32(", "))")))
                    if isinstance(u, dict):
                        for sub in u.get('inner', []):
                            walk(sub, False, True, gvar, path)
                    return

        # 4. Handle struct / array initializers (`InitListExpr`)
        if kind == 'InitListExpr':
            qt = node.get('type', {}).get('qualType', '')
            if '[' in qt:
                for idx, expr in enumerate(node.get('inner', [])):
                    walk(expr, False, True, gvar, f"{path}[{idx}]")
                return
            if '*' not in qt:
                m = re.search(r'\b(?:struct|union)\s+(\w+)', qt)
                rec_id = record_name_to_id.get(m.group(1)) if m else typedef_to_record_id.get(re.sub(r'\b(?:const|volatile)\b', '', qt).strip())
                fields = record_id_to_all_fields.get(rec_id, [])
                if fields and any(fid in marked_ids for fid, _ in fields):
                    for idx, expr in enumerate(node.get('inner', [])):
                        if idx < len(fields):
                            fid, fname = fields[idx]
                            if fid in marked_ids and expr.get('kind') != 'ImplicitValueInitExpr':
                                items = [(f".{fname}[{i}]", sub) for i, sub in enumerate(expr.get('inner', []))] if expr.get('kind') == 'InitListExpr' else [(f".{fname}", expr)]
                                for suffix, item in items:
                                    if item.get('kind') == 'ImplicitValueInitExpr':
                                        continue
                                    ispan = get_span(item)
                                    if ispan:
                                        if gvar is None:
                                            edits.append((ispan[0], ispan[1], 'wrap', ("sa_narrow32((const void *)(", "))")))
                                        else:
                                            raw_expr = src[ispan[0]:ispan[1]].decode('utf-8', errors='surrogateescape')
                                            edits.append((ispan[0], ispan[1], 'replace', "0U"))
                                            gvar['mut'] = True
                                            global_ctor_inits.append(f"    *(sa_ref32_t *)(unsigned long)&({gvar['name']}{path}{suffix}) = sa_narrow32((const void *)({raw_expr}));")
                        walk(expr, False, True, gvar, path)
                    return

        for extra_key in ('type', 'typeSourceInfo'):
            extra = node.get(extra_key)
            if isinstance(extra, dict):
                walk(extra, False, True, gvar, path)

        for child in node.get('inner', []):
            walk(child, False, child_in_expr, gvar, path)

    walk(ast)

    for s, e in strip_const_spans:
        if re.search(rb'\bconst\b', src[s:e]):
            edits.append((s, s, 'wrap', ('__attribute__((section(".data.sa1_ref32"))) ', "")))

    starts = {}
    ends = {}
    replaces = {}
    for s, e, op, val in edits:
        if op == 'replace':
            replaces[s] = (e, val)
        else:
            starts.setdefault(s, []).append((e, val[0]))
            ends.setdefault(e, []).append((s, val[1]))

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
    if global_ctor_inits:
        final_text += "\nstatic void __attribute__((constructor)) _sa_init_ref32(void) {\n" + "\n".join(global_ctor_inits) + "\n}\n"
    final_text = re.sub(
        r'\(\{\s*__typeof__\([^;{}]+\)\s+(__floats_\w+)\s*=\s*([^;{}]+);',
        lambda m: f"({{ __typeof__({m.group(2)}) {m.group(1)} = {m.group(2)};",
        final_text,
    )
    Path(i_path).write_text(final_text, encoding='utf-8', errors='surrogateescape')


if __name__ == '__main__':
    sep = sys.argv.index('--')
    clang_cmd = sys.argv[1:sep]
    i_path = sys.argv[sep + 1]
    lower_file(clang_cmd, i_path)

"""Binary Star: the chat page's look and scripts also find Open WebUI's controls in Chinese.

custom.css and the brand scripts pick out many of Open WebUI's controls by their names, such as
[aria-label="Chat history"] or button[aria-label^="Follow up:"], and Open WebUI translates those
names: in Chinese the follow-ups' button is "追问：…", so the rule never matched and the page lost
that part of its look (the follow-ups lost their Edit and fold, the drawer its styling...).

The image build runs this on the brand files it copied into build/static. Each such selector
becomes :is(the English one, the same name in each language below), with the names taken from
the translation files of the Open WebUI being built, so an upgrade that rewords a name is
followed. A name Open WebUI doesn't translate stays as it is. For a prefix (^=) the translation's
text before its first {{placeholder}} is the prefix ("Follow up: {{question}}" → "追问：").

  python3 locale_labels.py BUILD_DIR BRAND_DIR

rewrites, in BUILD_DIR/static, each .css and .js file that BRAND_DIR has. It stops the build when
a language's translation file can't be found or read.
"""
import os
import re
import sys

LANGS = ['zh-CN', 'zh-TW']
ATTRS = 'aria-label|title|placeholder'
SELECTOR = re.compile(r'(?<!:is\()\[(' + ATTRS + r')([\^]?)=(?:"((?:[^"\\]|\\.)*)"|([^\]\s"\']+))\]')
TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([A-Za-z_$][\w$]*)|(\S)')
ESCAPE = re.compile(r'\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|.)', re.S)
SIMPLE = {'n': '\n', 't': '\t', 'r': '\r', 'b': '\b', 'f': '\f', 'v': '\v', '0': '\0'}


def unescape(body):
    """A JavaScript string literal's text (between its quotes) as the string it makes."""
    def one(m):
        e = m.group(1)
        if e[0] in 'ux' and len(e) > 1:
            return chr(int(e.strip('ux{}'), 16))
        return SIMPLE.get(e, e)
    return ESCAPE.sub(one, body)


def chunk_for(build, lang):
    """The JS module that holds lang's translation file, from the import map that loads it."""
    want = re.compile(r'"\./locales/' + re.escape(lang) + r'/translation\.json":\(\)=>.{0,80}?import\("\./([\w-]+\.js)"\)')
    for root, _, files in os.walk(os.path.join(build, '_app', 'immutable')):
        for f in files:
            if not f.endswith('.js'):
                continue
            path = os.path.join(root, f)
            with open(path, encoding='utf-8', errors='replace') as h:
                m = want.search(h.read())
            if m:
                return os.path.join(root, m.group(1))
    return None


def read_translations(path):
    """English → translated, from the module Vite made of a translation.json: string constants
    (const e="…",t="…") and one object of "English":"translated" or Name:constant pairs."""
    with open(path, encoding='utf-8') as h:
        src = h.read()
    consts, pairs, toks = {}, {}, []
    for m in TOKEN.finditer(src):
        if m.group(1) is not None:
            toks.append(('s', unescape(m.group(1))))
        elif m.group(2) is not None:
            toks.append(('n', m.group(2)))
        else:
            toks.append(('p', m.group(3)))
    for i in range(len(toks) - 2):
        (k1, v1), (k2, v2), (k3, v3) = toks[i], toks[i + 1], toks[i + 2]
        if k1 == 'n' and v2 == '=' and k3 == 's':
            consts[v1] = v3                                  # e="摘要"
    for i in range(1, len(toks) - 2):
        (k0, v0), (k1, v1), (k2, v2), (k3, v3) = toks[i - 1], toks[i], toks[i + 1], toks[i + 2]
        if v0 in ('{', ',') and k1 in ('s', 'n') and v2 == ':' and k3 in ('s', 'n'):
            value = v3 if k3 == 's' else consts.get(v3)
            if isinstance(value, str):
                pairs.setdefault(v1, value)                  # "Chat history":"对话历史", Close:x
    return pairs


def translate(name, op, table):
    if op == '':
        t = table.get(name)
        return t if t and '{{' not in t else None
    # a prefix: the key that goes on from it straight into a placeholder ("Follow up: {{question}}")
    keys = [k for k in table if k.startswith(name) and re.match(r'^[\s:]*\{\{', k[len(name):])]
    if not keys:
        return None
    t = table[min(keys, key=len)].split('{{')[0]
    return t or None


def rewrite(text, tables, js):
    count = 0

    def sub(m):
        nonlocal count
        attr, op, quoted, bare = m.groups()
        name = unescape(quoted) if quoted is not None else bare
        names = []
        for table in tables:
            t = translate(name, op, table)
            if t and t != name and t not in names:
                names.append(t)
        if not names:
            return m.group(0)
        count += 1
        q = '\\"' if js else '"'
        alts = ','.join(f'[{attr}{op}={q}{t.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}{q}]' for t in names)
        return f':is({m.group(0)},{alts})'

    return SELECTOR.sub(sub, text), count


def main(build, brand):
    tables = []
    for lang in LANGS:
        path = chunk_for(build, lang)
        if not path:
            sys.exit(f'locale_labels: no translation file for {lang} in {build}')
        table = read_translations(path)
        if len(table) < 1000 or 'Chat history' not in table:
            sys.exit(f'locale_labels: {path} ({lang}) read as {len(table)} names, not a translation file')
        tables.append(table)
    total = 0
    for f in sorted(os.listdir(brand)):
        target = os.path.join(build, 'static', f)
        if not f.endswith(('.css', '.js')) or not os.path.isfile(target):
            continue
        with open(target, encoding='utf-8') as h:
            text = h.read()
        text, n = rewrite(text, tables, f.endswith('.js'))
        if n:
            with open(target, 'w', encoding='utf-8') as h:
                h.write(text)
            print(f'locale_labels: {f}: {n} selectors', file=sys.stderr)
        total += n
    print(f'locale_labels: {total} selectors also match {", ".join(LANGS)}', file=sys.stderr)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])

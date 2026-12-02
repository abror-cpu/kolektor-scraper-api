import html
import re
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}

P_CLOSING_TAGS = {"p", "div", "article", "section", "ul", "ol", "table", "h1", "h2", "h3", "h4"}


class DOMNode:
    __slots__ = ("tag", "attrs", "parent", "children", "text_parts")

    def __init__(self, tag: str, attrs: Optional[Dict[str, str]] = None, parent: Optional["DOMNode"] = None):
        self.tag = tag.lower()
        self.attrs: Dict[str, str] = attrs or {}
        self.parent = parent
        self.children: List["DOMNode"] = []
        self.text_parts: List[str] = []

    @property
    def classes(self) -> List[str]:
        cls = self.attrs.get("class", "")
        return cls.split() if cls else []

    def get_text(self, separator: str = " ") -> str:
        chunks: List[str] = []
        self._collect_text(chunks)
        return "".join(chunks)

    def _collect_text(self, out: List[str]) -> None:
        if self.tag in ("script", "style", "noscript"):
            return
        if self.tag == "#text":
            out.append("".join(self.text_parts))
            return
        if self.tag == "br":
            out.append("\n")
            return
        for child in self.children:
            child._collect_text(out)

    def inner_html(self) -> str:
        parts: List[str] = []
        for ch in self.children:
            parts.append(ch.outer_html())
        return "".join(parts)

    def outer_html(self) -> str:
        if self.tag == "#text":
            return html.escape("".join(self.text_parts))
        attr_str = "".join(
            f' {k}="{html.escape(v, quote=True)}"' for k, v in self.attrs.items()
        )
        if self.tag in VOID_TAGS:
            return f"<{self.tag}{attr_str}>"
        return f"<{self.tag}{attr_str}>{self.inner_html()}</{self.tag}>"


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = DOMNode("#document")
        self.stack: List[DOMNode] = [self.root]

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        current = self.stack[-1]
        if len(self.stack) > 1:
            if (
                (current.tag == "p" and t in P_CLOSING_TAGS)
                or (current.tag == "li" and t == "li")
                or (current.tag in ("td", "th") and t in ("td", "th"))
                or (current.tag == "tr" and t == "tr")
                or (current.tag == "option" and t == "option")
            ):
                self.stack.pop()
                current = self.stack[-1]

        attr_dict: Dict[str, str] = {}
        for k, v in attrs:
            if k:
                attr_dict[k.lower()] = v if v is not None else ""

        node = DOMNode(t, attr_dict, parent=current)
        current.children.append(node)
        if t not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        current = self.stack[-1]
        attr_dict = {k.lower(): (v if v is not None else "") for k, v in attrs if k}
        node = DOMNode(t, attr_dict, parent=current)
        current.children.append(node)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in VOID_TAGS:
            return
        for idx in range(len(self.stack) - 1, 0, -1):
            if self.stack[idx].tag == t:
                del self.stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        if not data:
            return
        current = self.stack[-1]
        txt = DOMNode("#text", parent=current)
        txt.text_parts.append(data)
        current.children.append(txt)


def parse_html(raw_html: str) -> DOMNode:
    builder = _TreeBuilder()
    builder.feed(raw_html or "")
    builder.close()
    return builder.root


_ATTR_RE = re.compile(r"""^\[\s*([a-zA-Z0-9_:-]+)\s*(?:([~|^$*]?=)\s*['"]?([^'"\]]*)['"]?)?\s*\]""")
_PSEUDO_RE = re.compile(r"""^:(first-child|last-child|nth-child\(\s*(\d+)\s*\))""")
_IDENT_RE = re.compile(r"""^[a-zA-Z0-9_-]+""")


def _parse_simple_selector(token: str) -> Dict:
    spec = {
        "tag": None,
        "id": None,
        "classes": [],
        "attrs": [],
        "pseudo": None,
        "nth": None,
    }
    s = token.strip()
    if not s or s in ("*", ":scope"):
        return spec

    if s[0] not in ".#:[":
        m = _IDENT_RE.match(s)
        if m:
            spec["tag"] = m.group(0).lower()
            s = s[m.end():]

    while s:
        if s.startswith("."):
            m = _IDENT_RE.match(s[1:])
            if not m:
                break
            spec["classes"].append(m.group(0))
            s = s[1 + m.end():]
        elif s.startswith("#"):
            m = _IDENT_RE.match(s[1:])
            if not m:
                break
            spec["id"] = m.group(0)
            s = s[1 + m.end():]
        elif s.startswith("["):
            m = _ATTR_RE.match(s)
            if not m:
                break
            spec["attrs"].append((m.group(1).lower(), m.group(2), m.group(3)))
            s = s[m.end():]
        elif s.startswith(":"):
            m = _PSEUDO_RE.match(s)
            if not m:
                break
            if m.group(1).startswith("nth-child"):
                spec["pseudo"] = "nth-child"
                spec["nth"] = int(m.group(2))
            else:
                spec["pseudo"] = m.group(1)
            s = s[m.end():]
        else:
            break
    return spec


def _element_siblings(node: DOMNode) -> List[DOMNode]:
    if not node.parent:
        return [node]
    return [c for c in node.parent.children if not c.tag.startswith("#")]


def _matches_simple(node: DOMNode, spec: Dict) -> bool:
    if node.tag.startswith("#"):
        return False
    if spec["tag"] and node.tag != spec["tag"]:
        return False
    if spec["id"] and node.attrs.get("id") != spec["id"]:
        return False
    if spec["classes"]:
        node_classes = set(node.classes)
        for cls in spec["classes"]:
            if cls not in node_classes:
                return False
    for attr_name, op, expected in spec["attrs"]:
        if attr_name not in node.attrs:
            return False
        actual = node.attrs.get(attr_name, "")
        if op is None:
            continue
        elif op == "=" and actual != expected:
            return False
        elif op == "*=" and expected not in actual:
            return False
        elif op == "^=" and not actual.startswith(expected):
            return False
        elif op == "$=" and not actual.endswith(expected):
            return False
        elif op == "~=" and expected not in actual.split():
            return False
        elif op == "|=" and not (actual == expected or actual.startswith(expected + "-")):
            return False

    if spec["pseudo"]:
        sibs = _element_siblings(node)
        if not sibs:
            return False
        if spec["pseudo"] == "first-child" and sibs[0] is not node:
            return False
        if spec["pseudo"] == "last-child" and sibs[-1] is not node:
            return False
        if spec["pseudo"] == "nth-child":
            idx = sibs.index(node) + 1
            if idx != spec["nth"]:
                return False
    return True


def _tokenize_selector_chain(selector: str) -> List[Tuple[str, Dict]]:
    """Split a single selector into [(combinator, spec), ...] where combinator is ' ' or '>'."""
    tokens: List[str] = []
    buf: List[str] = []
    in_bracket = 0
    for ch in selector.strip():
        if ch == "[":
            in_bracket += 1
            buf.append(ch)
        elif ch == "]":
            in_bracket = max(0, in_bracket - 1)
            buf.append(ch)
        elif in_bracket == 0 and ch == ">":
            if buf:
                t = "".join(buf).strip()
                if t:
                    tokens.append(t)
                buf = []
            tokens.append(">")
        elif in_bracket == 0 and ch.isspace():
            if buf:
                t = "".join(buf).strip()
                if t:
                    tokens.append(t)
                buf = []
        else:
            buf.append(ch)
    if buf:
        t = "".join(buf).strip()
        if t:
            tokens.append(t)

    steps: List[Tuple[str, Dict]] = []
    comb = " "
    for tok in tokens:
        if tok == ">":
            comb = ">"
        else:
            steps.append((comb, _parse_simple_selector(tok)))
            comb = " "
    return steps


def _descendants(node: DOMNode) -> List[DOMNode]:
    out: List[DOMNode] = []
    for ch in node.children:
        if not ch.tag.startswith("#"):
            out.append(ch)
            out.extend(_descendants(ch))
    return out


def select_all(root: DOMNode, selector: str) -> List[DOMNode]:
    sel = (selector or "").strip()
    if not sel or sel == ":scope":
        return [root] if not root.tag.startswith("#") else [c for c in root.children if not c.tag.startswith("#")]

    # Split top-level comma groups (ignoring commas inside brackets/parens)
    groups: List[str] = []
    buf: List[str] = []
    depth = 0
    for ch in sel:
        if ch in "[(":
            depth += 1
            buf.append(ch)
        elif ch in "])":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == "," and depth == 0:
            if "".join(buf).strip():
                groups.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if "".join(buf).strip():
        groups.append("".join(buf).strip())

    seen_ids = set()
    final_nodes: List[DOMNode] = []

    for grp in groups:
        steps = _tokenize_selector_chain(grp)
        if not steps:
            continue
        current = [root]
        for comb, spec in steps:
            next_nodes: List[DOMNode] = []
            local_seen = set()
            for base in current:
                candidates = (
                    [c for c in base.children if not c.tag.startswith("#")]
                    if comb == ">"
                    else _descendants(base)
                )
                for cand in candidates:
                    if id(cand) not in local_seen and _matches_simple(cand, spec):
                        local_seen.add(id(cand))
                        next_nodes.append(cand)
            current = next_nodes
            if not current:
                break

        for n in current:
            if id(n) not in seen_ids:
                seen_ids.add(id(n))
                final_nodes.append(n)

    return final_nodes


def select_one(root: DOMNode, selector: str) -> Optional[DOMNode]:
    matches = select_all(root, selector)
    return matches[0] if matches else None


def extract_node_value(node: DOMNode, attr: str = "text") -> str:
    mode = (attr or "text").strip().lower()
    if mode in ("text", "innertext", "textcontent"):
        return node.get_text()
    if mode in ("html", "innerhtml"):
        return node.inner_html()
    if mode == "outerhtml":
        return node.outer_html()
    if mode.startswith("@"):
        mode = mode[1:]
    return node.attrs.get(mode, "")

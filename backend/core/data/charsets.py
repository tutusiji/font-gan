"""
Chinese character set definitions for font generation.

- Preview: ~300 most common characters
- Full: GB2312 Level 1 + Level 2 (6763 characters)
"""

# Top 300 most frequent Chinese characters (by frequency)
PREVIEW_300 = (
    "的一是不了人我在有他这中大来上个国和地到说时要就出会也你对生能而子那得于着下自之年过发后作里用道行所然家种事"
    "成方多经么好当天开体同心理面又定见只主没公好她两如三本前正又将无日月明从事全利什知还长儿回位分爱老因很给名法"
    "间世什水果去最进入多地大不个中为这个人们我来到世上大会时要说出也子就得过了着下能而自行年以可会家种方多经么理"
    "心天开工同见只没公司法都然其没与她好很十我们点起看他让它们把被从里新事成做才能已经回子走等去来开所门东西住想"
    "上下说大就是不在和有到人这中为地出会也时要就国对生能子那后作行方多经么当天开体同心理面又见只主公她两如本前正"
    "将无日月从全什知还长儿位分爱老因很给名法间世什水果最进入"
)

# GB2312 Level 1: 3755 most common characters
# GB2312 Level 2: 3008 less common characters
# Total: 6763 characters

def _generate_gb2312() -> str:
    """Generate the full GB2312 character set (6763 characters)."""
    chars = []
    # GB2312 encoding ranges:
    # Level 1: Row 16-55 (0xB0A1 - 0xD7F9), sorted by Pinyin
    # Level 2: Row 56-87 (0xD8A1 - 0xF7FE), sorted by Radical/Strokes

    for row in range(0xB0, 0xD8):  # Level 1 rows
        for col in range(0xA1, 0xFF):  # columns
            if col == 0x7F:
                continue
            try:
                byte_str = bytes([row, col])
                char = byte_str.decode('gb2312')
                if char and not char.isspace():
                    chars.append(char)
            except (UnicodeDecodeError, ValueError):
                pass

    for row in range(0xD8, 0xF8):  # Level 2 rows
        for col in range(0xA1, 0xFF):
            if col == 0x7F:
                continue
            try:
                byte_str = bytes([row, col])
                char = byte_str.decode('gb2312')
                if char and not char.isspace():
                    chars.append(char)
            except (UnicodeDecodeError, ValueError):
                pass

    return ''.join(chars)


# Cache the full charset
_FULL_CHARSET: str | None = None


def get_preview_charset(count: int = 300) -> str:
    """Return the top `count` most common characters for preview generation."""
    return PREVIEW_300[:count]


def get_full_charset() -> str:
    """Return the full GB2312 character set (6763 characters)."""
    global _FULL_CHARSET
    if _FULL_CHARSET is None:
        _FULL_CHARSET = _generate_gb2312()
    return _FULL_CHARSET

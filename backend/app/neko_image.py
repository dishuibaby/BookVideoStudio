"""Neko synchronous image route, isolated from APIMart and audio credentials."""
NEKO_PROFILE_ID = "image-neko-gpt-image-2"
NEKO_BASE_URL = "https://api.790053500.com/v1"
NEKO_MODEL = "gpt-image-2"
NEKO_QUALITY_OPTIONS = (("", "平台默认"), ("low", "低（Low）"),
                        ("medium", "中（Medium）"), ("high", "高（High）"))
NEKO_PROFILE = {
    "id": NEKO_PROFILE_ID, "kind": "image", "provider": "neko",
    "name": "鑫旺 Neko · GPT Image 2（测试）", "base_url": NEKO_BASE_URL,
    "model": NEKO_MODEL, "secret_ref": "neko-image", "proxy_mode": "direct",
}


def request_quality(config):
    quality = config.get("quality") or ""
    if quality not in dict(NEKO_QUALITY_OPTIONS):
        raise ValueError("鑫旺 Neko 画质请选择平台默认、低、中或高")
    return quality


def request_size(ratio, resolution):
    # The relay's verified input sizes are orientation presets, not arbitrary
    # aspect ratios. Preserve the original image; final rendering fits/crops it
    # to the project's canvas using the existing renderer. Never claim 2K/4K.
    if resolution != "1K":
        raise ValueError("鑫旺 Neko GPT Image 2 本版仅开放 1K 档；2K/4K 尚未验证")
    width, height = (int(part) for part in ratio.split(":"))
    return "1024x1024" if width == height else "1024x1536" if width < height else "1536x1024"

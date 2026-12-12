"""Local music suggestions for book videos."""

from pathlib import Path

# Title, version hint and search terms.
CATALOG = {
    "历史厚重": [
        ["故宫的记忆", "S.E.N.S. · Palace Memories", "故宫的记忆 神思者"],
        ["英雄的黎明", "横山菁儿", "英雄的黎明 横山菁儿"],
        ["Cornfield Chase", "Hans Zimmer", "Cornfield Chase Hans Zimmer"],
    ],
    "悲情宿命": [
        ["痴情冢", "奕宸 纯音乐版", "痴情冢 纯音乐 奕宸"],
        ["乱红", "陈悦", "乱红 陈悦"],
        ["琵琶语", "林海", "琵琶语 林海"],
        ["雪千寻", "胡伟立", "雪千寻 胡伟立"],
    ],
    "温暖怀旧": [
        ["故乡的原风景", "宗次郎", "故乡的原风景 宗次郎"],
        ["安和桥", "宋冬野原曲，伴奏版待核", "安和桥 伴奏"],
        ["River Flows in You", "Yiruma", "River Flows in You Yiruma"],
        ["My Soul", "July", "My Soul July"],
    ],
    "情感遗憾": [
        ["我爱你不用归期", "钢琴纯音乐版，曲名待核", "我爱你不用归期"],
        ["风居住的街道", "矶村由纪子", "风居住的街道 矶村由纪子"],
        ["夜的钢琴曲五", "石进", "夜的钢琴曲五 石进"],
        ["かたわれ時", "RADWIMPS · Katawaredoki", "かたわれ時 RADWIMPS"],
        ["Kiss the Rain", "Yiruma · 雨的印记", "Kiss the rain Yiruma"],
    ],
    "治愈成长": [
        ["吟游诗人的诗歌", "手册原名，版本待核", "吟游诗人的诗歌"],
        ["所念皆星河", "CMJ", "所念皆星河 CMJ"],
        ["Flower Dance", "DJ OKAWARI", "Flower Dance DJ Okawari"],
        ["The Truth That You Leave", "Pianoboy 高至豪", "The truth that you leave Pianoboy"],
    ],
    "激昂逆袭": [
        ["Time", "Hans Zimmer · Inception", "Time Hans Zimmer Inception"],
        ["Experience", "Ludovico Einaudi", "Experience Ludovico Einaudi"],
        ["Victory", "Two Steps From Hell", "Victory Two Steps From Hell"],
    ],
}


def library_root(store):
    return Path(store.root).resolve() / "library" / "bgm"


def pool_file(store, path, extensions):
    root = library_root(store)
    return (path.parent.parent == root and path.parent.name in CATALOG
            and path.suffix.lower() in extensions and path.is_file())


def music_library(store, extensions):
    root = library_root(store)
    tracks = []
    for pool in CATALOG:
        folder = root / pool
        if not folder.is_dir() or folder.resolve() != folder:
            continue
        for path in sorted(folder.iterdir()):
            if path.resolve() == path and pool_file(store, path, extensions):
                tracks.append({"pool": pool, "name": path.stem, "path": str(path)})
    return {"root": str(root), "catalog": CATALOG, "tracks": tracks}

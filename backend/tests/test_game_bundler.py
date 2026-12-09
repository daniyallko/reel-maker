import pytest

from app.original_games.bundler import MAX_HTML_BYTES, bundle_game_html


def test_bundle_inlines_local_scripts_styles_and_injects_csp(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "styles.css").write_text("body { background: #10151c; margin: 0; }", encoding="utf-8")
    (tmp_path / "src" / "game.js").write_text("window.__GAME_BOOTED = true; console.log('ready');", encoding="utf-8")
    (tmp_path / "src" / "index.html").write_text(
        "<!doctype html><html><head><link rel='stylesheet' href='./styles.css'></head>"
        "<body><canvas id='c'></canvas><script src='./game.js'></script></body></html>",
        encoding="utf-8",
    )

    bundled = bundle_game_html(tmp_path, "src/index.html")
    assert "background: #10151c" in bundled
    assert "window.__GAME_BOOTED = true" in bundled
    assert '<script src=' not in bundled
    assert '<link ' not in bundled
    assert 'http-equiv="Content-Security-Policy"' in bundled
    assert "connect-src 'none'" in bundled


def test_bundle_falls_back_to_src_when_dist_missing(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "index.html").write_text("<!doctype html><html><body><canvas></canvas><script>1+1;</script></body></html>", encoding="utf-8")
    bundled = bundle_game_html(tmp_path)
    assert "<canvas></canvas>" in bundled


def test_bundle_blocks_path_traversal_and_external_cdn_refs(tmp_path):
    outside = tmp_path.parent / "host-secret.js"
    outside.write_text("window.secret = 1;", encoding="utf-8")
    workspace = tmp_path / "build"
    workspace.mkdir()
    (workspace / "src").mkdir()

    (workspace / "src" / "traversal.html").write_text(
        "<!doctype html><html><body><script src='../../host-secret.js'></script></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="outside the build workspace"):
        bundle_game_html(workspace, "src/traversal.html")

    (workspace / "src" / "cdn.html").write_text(
        "<!doctype html><html><body><script src='https://cdn.jsdelivr.net/npm/three/build/three.min.js'></script></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="External URL"):
        bundle_game_html(workspace, "src/cdn.html")

    (workspace / "src" / "css_url.html").write_text(
        "<!doctype html><html><head><style>body{background:url(http://evil.example/bg.png)}</style></head><body></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="External CSS URL"):
        bundle_game_html(workspace, "src/css_url.html")

    (workspace / "src" / "dangling_import.html").write_text(
        "<!doctype html><html><body><script type='module'>import { x } from './other.js';</script></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Unresolved ES module import"):
        bundle_game_html(workspace, "src/dangling_import.html")


def test_bundle_rejects_oversized_output(tmp_path):
    (tmp_path / "index.html").write_text("<html><body>" + ("a" * (MAX_HTML_BYTES + 100)) + "</body></html>", encoding="utf-8")
    with pytest.raises(ValueError, match="budget"):
        bundle_game_html(tmp_path, "index.html")


def test_bundle_escapes_uppercase_close_tags_and_blocks_side_effect_es_imports(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "upper.css").write_text("/* </STYLE> */ body { color: #fff; }", encoding="utf-8")
    (tmp_path / "src" / "upper.js").write_text("window.__TAG = '</SCRIPT>';", encoding="utf-8")
    (tmp_path / "src" / "index.html").write_text(
        "<!doctype html><html><head><link rel='stylesheet' href='./upper.css'></head>"
        "<body><canvas></canvas><script src='./upper.js'></script></body></html>",
        encoding="utf-8",
    )
    bundled = bundle_game_html(tmp_path, "src/index.html")
    assert "</SCRIPT>" not in bundled
    assert "</STYLE>" not in bundled
    assert "<\\/script>" in bundled.lower()
    assert "<\\/style>" in bundled.lower()

    (tmp_path / "src" / "sideeffect.html").write_text(
        "<!doctype html><html><body><script type='module'>import './boot.js';</script></body></html>",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Unresolved ES module import"):
        bundle_game_html(tmp_path, "src/sideeffect.html")

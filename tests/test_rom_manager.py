import os

from src.core import gamelist as gl
from src.core import rom_manager as rm


def _touch(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def test_delete_bin_keeps_cue_metadata_and_media(tmp_path):
    system = str(tmp_path / "psx")
    cue, binf = os.path.join(system, "Oyun.cue"), os.path.join(system, "Oyun.bin")
    _touch(cue); _touch(binf)
    _touch(os.path.join(system, "images", "Oyun.jpg"))
    gl.write_game_entry(system, cue, {"name": "Oyun"}, "./images/Oyun.jpg")

    res = rm.delete_games([{"name": "Oyun.bin", "path": binf}], system)

    assert res["success"] == ["Oyun.bin"]
    assert os.path.exists(cue)
    assert os.path.exists(os.path.join(system, "images", "Oyun.jpg"))
    assert gl.read_gamelist(system).has(cue)


def test_delete_removes_rom_entry_and_suffixed_media(tmp_path):
    system = str(tmp_path / "snes")
    rom = os.path.join(system, "Mario.sfc")
    _touch(rom)
    _touch(os.path.join(system, "images", "Mario-image.png"))
    _touch(os.path.join(system, "images", "Mario-thumb.png"))
    _touch(os.path.join(system, "videos", "Mario-video.mp4"))
    _touch(os.path.join(system, "images", "Mario Kart-image.png"))  # başka oyun
    gl.write_game_entry(system, rom, {"name": "Mario"})

    res = rm.delete_games([{"name": "Mario.sfc", "path": rom}], system)

    assert res["success"] == ["Mario.sfc"]
    assert not os.path.exists(rom)
    assert os.listdir(os.path.join(system, "images")) == ["Mario Kart-image.png"]
    assert os.listdir(os.path.join(system, "videos")) == []
    assert len(gl.read_gamelist(system)) == 0


def test_failed_rom_delete_keeps_metadata(tmp_path, monkeypatch):
    system = str(tmp_path / "snes")
    rom = os.path.join(system, "Mario.sfc")
    _touch(rom)
    _touch(os.path.join(system, "images", "Mario.jpg"))
    gl.write_game_entry(system, rom, {"name": "Mario"}, "./images/Mario.jpg")

    real_remove = os.remove
    def fake_remove(p):
        if p == rom:
            raise PermissionError("salt okunur")
        real_remove(p)
    monkeypatch.setattr(rm.os, "remove", fake_remove)

    res = rm.delete_games([{"name": "Mario.sfc", "path": rom}], system)

    assert res["success"] == [] and len(res["failed"]) == 1
    assert os.path.exists(os.path.join(system, "images", "Mario.jpg"))
    assert gl.read_gamelist(system).has(rom)


def test_overwrite_failure_keeps_existing_rom(tmp_path, monkeypatch):
    src_dir, system = tmp_path / "src", tmp_path / "snes"
    _touch(str(src_dir / "Mario.sfc"), b"YENI")
    _touch(str(system / "Mario.sfc"), b"ESKI")

    def broken_copy(inp, out, length=0):
        out.write(b"YA")
        raise OSError("kart çıkarıldı")
    monkeypatch.setattr(rm.shutil, "copyfileobj", broken_copy)

    res = rm.add_roms([str(src_dir / "Mario.sfc")], str(system),
                      conflict_callback=lambda f, r: "overwrite")

    assert len(res["failed"]) == 1
    assert (system / "Mario.sfc").read_bytes() == b"ESKI"
    assert os.listdir(system) == ["Mario.sfc"]  # geçici dosya kalmadı


def test_overwrite_success_and_remaining_count(tmp_path):
    src_dir, system = tmp_path / "src", tmp_path / "snes"
    for n in ("a.sfc", "b.sfc", "c.sfc"):
        _touch(str(src_dir / n), b"YENI")
        _touch(str(system / n), b"ESKI")
    seen = []
    def cb(filename, remaining):
        seen.append(remaining)
        return "overwrite"

    res = rm.add_roms([str(src_dir / n) for n in ("a.sfc", "b.sfc", "c.sfc")], str(system), cb)

    assert seen == [2, 1, 0]
    assert len(res["success"]) == 3
    assert (system / "b.sfc").read_bytes() == b"YENI"


def test_delete_cue_also_deletes_its_bins(tmp_path):
    from src.core import drive_detector as dd
    psx = tmp_path / "psx"
    _touch(str(psx / "Oyun (Track 1).bin"))
    _touch(str(psx / "Oyun (Track 2).bin"))
    _touch(str(psx / "Baska.bin"))
    (psx / "Oyun.cue").write_text('FILE "Oyun (Track 1).bin" BINARY\nFILE "Oyun (Track 2).bin" BINARY\n')

    roms = [r for r in dd.get_system_roms(str(tmp_path), "psx") if r["name"] == "Oyun.cue"]
    res = rm.delete_games(roms, str(psx))

    assert res["success"] == ["Oyun.cue"]
    assert os.listdir(psx) == ["Baska.bin"]


def test_adding_cue_copies_referenced_bins(tmp_path):
    src, dest = tmp_path / "indirilenler", tmp_path / "psx"
    os.makedirs(dest)
    _touch(str(src / "Oyun.bin"), b"DATA")
    (src / "Oyun.cue").write_text('FILE "Oyun.bin" BINARY\n')

    res = rm.add_roms([str(src / "Oyun.cue")], str(dest))

    assert sorted(res["success"]) == ["Oyun.bin", "Oyun.cue"]
    assert (dest / "Oyun.bin").read_bytes() == b"DATA"


def test_cue_with_path_traversal_is_ignored(tmp_path):
    from src.core.multifile import referenced_files
    cue = tmp_path / "psx" / "Kotu.cue"
    _touch(str(cue))
    cue.write_text('FILE "../../gizli.bin" BINARY\nFILE "/etc/passwd" BINARY\nFILE "ok.bin" BINARY\n')
    assert referenced_files(str(cue)) == [str(tmp_path / "psx" / "ok.bin")]

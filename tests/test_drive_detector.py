import os

from src.core import drive_detector as dd


def _touch(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def test_windows_drive_filter():
    f = dd._is_candidate_windows_drive
    assert not f("C:\\", "rw,fixed", system_drive="C:")
    assert f("D:\\", "rw,fixed", system_drive="C:")          # USB kart okuyucu "fixed" görünebilir
    assert f("E:\\", "rw,removable", system_drive="C:")
    assert not f("F:\\", "cdrom", system_drive="C:")
    assert not f("Z:\\", "rw,remote", system_drive="C:")
    assert not f("A:\\", "rw,removable", system_drive="C:")


def test_uppercase_system_folder_name_is_kept(tmp_path):
    os.makedirs(tmp_path / "SNES")
    os.makedirs(tmp_path / "nes")
    res = dd.check_emuelec_structure(str(tmp_path))
    assert res["is_emuelec"]
    assert res["systems"] == ["nes", "SNES"]


def test_saves_and_states_are_hidden(tmp_path):
    system = tmp_path / "snes"
    for n in ("Mario.sfc", "Mario.srm", "Mario.state", "Mario.state3", "Mario.state.auto",
              "notes.txt", "gamelist.xml", "gamelist.xml.bak", "._Mario.sfc"):
        _touch(str(system / n))
    names = [r["name"] for r in dd.get_system_roms(str(tmp_path), "snes")]
    assert names == ["Mario.sfc"]


def test_cue_and_m3u_group_their_files(tmp_path):
    psx = tmp_path / "psx"
    _touch(str(psx / "Tek (Track 1).bin"), b"1" * 10)
    _touch(str(psx / "Tek (Track 2).bin"), b"2" * 5)
    (psx / "Tek.cue").write_text(
        'FILE "Tek (Track 1).bin" BINARY\n  TRACK 01 MODE2/2352\n'
        'FILE "Tek (Track 2).bin" BINARY\n  TRACK 02 AUDIO\n')
    ff = psx / "FF7"
    for d in (1, 2):
        _touch(str(ff / f"FF7 (Disc {d}).bin"))
        (ff / f"FF7 (Disc {d}).cue").write_text(f'FILE "FF7 (Disc {d}).bin" BINARY\n')
    (ff / "FF7.m3u").write_text("FF7 (Disc 1).cue\nFF7 (Disc 2).cue\n")
    _touch(str(psx / "Yalniz.bin"))

    roms = {r["name"]: r for r in dd.get_system_roms(str(tmp_path), "psx")}
    assert sorted(roms) == ["FF7.m3u", "Tek.cue", "Yalniz.bin"]
    assert len(roms["FF7.m3u"]["companions"]) == 4
    assert roms["Tek.cue"]["size"] == (psx / "Tek.cue").stat().st_size + 15

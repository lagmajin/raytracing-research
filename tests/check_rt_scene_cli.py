"""Standard-library tests for the read-only .rt scene checker."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import check_rt_scene


def run(scene, *args):
    return subprocess.run([sys.executable, str(ROOT / "tools" / "check_rt_scene.py"),
                           str(scene), *args], capture_output=True, text=True)


def main():
    with tempfile.TemporaryDirectory(prefix="rt-scene-check-") as temp:
        root = Path(temp)
        scene_dir = root / "scenes"
        external_dir = root / "shared-assets"
        scene_dir.mkdir()
        external_dir.mkdir()
        local_map = scene_dir / "base.pfm"
        external_map = external_dir / "detail.pfm"
        local_map.write_bytes(b"asset placeholder")
        external_map.write_bytes(b"external placeholder")
        scene = scene_dir / "good.rt"
        scene_text = "\n".join((
            "# checker reads, never rewrites the scene",
            "size 16 8",
            "camera 0 0 3  0 0 0  0 1 0  45",
            "material base diffuse 0.5 0.5 0.5",
            "albedo-map base base.pfm",
            f"normal-map {external_map}",
            "uv-transform base 1 1 0 0",
            "sphere base 0 0 0 1",
            ""))
        scene.write_text(scene_text, encoding="utf-8")
        before = scene.read_bytes()
        result = run(scene)
        assert result.returncode == 0, result.stderr
        assert "external_asset" in result.stdout
        assert scene.read_bytes() == before
        assert external_map.read_bytes() == b"external placeholder"

        parsed = check_rt_scene.check_scene(scene)[1]
        assert [(item.code, item.line) for item in parsed if item.code == "external_asset"] == [
            ("external_asset", 6)]

        sub = scene_dir / "sub"
        nested = sub / "nested"
        nested.mkdir(parents=True)
        (sub / "sub-opacity.pfm").write_bytes(b"local asset placeholder")
        (nested / "materials.rt").write_text(
            "material nested diffuse 0.2 0.3 0.4\n", encoding="utf-8")
        defs_text = "\n".join((
            "include nested/materials.rt",
            "material imported diffuse 0.6 0.5 0.4",
            "opacity-map sub-opacity.pfm",
            ""))
        (sub / "defs.rt").write_text(defs_text, encoding="utf-8")
        included_scene = scene_dir / "included.rt"
        included_text = "\n".join((
            "size 16 8",
            "camera 0 0 3 0 0 0 0 1 0 45",
            "include sub/defs.rt",
            "sphere imported 0 0 0 1",
            "sphere nested 2 0 0 1",
            ""))
        included_scene.write_text(included_text, encoding="utf-8")
        included_result = run(included_scene)
        assert included_result.returncode == 0, included_result.stdout + included_result.stderr

        linked = scene_dir / "linked.rt"
        linked.write_text("\n".join((
            "size 8 8", "camera 0 0 3 0 0 0 0 1 0 45",
            "material base diffuse .5 .5 .5", "material lamp light 1 1 1",
            "object receiver", "sphere base 0 0 0 1", "object key",
            "quad lamp 0 2 0 1 0 0 0 0 1", "light-link key include receiver",
            "shadow-link key exclude receiver", "")), encoding="utf-8")
        linked_result = run(linked, "--json")
        assert linked_result.returncode == 0, linked_result.stdout + linked_result.stderr
        linked.write_text(linked.read_text(encoding="utf-8") + "shadow-link missing exclude nowhere\n", encoding="utf-8")
        linked_result = run(linked, "--json")
        linked_codes = {item['code'] for item in json.loads(linked_result.stdout)['diagnostics']}
        assert linked_result.returncode == 1 and {'unresolved_light_object','unresolved_link_object'} <= linked_codes

        # A set can be referenced before its definition, including across an
        # include boundary; its members can be defined later in the main file.
        (sub / 'link-sets.rt').write_text('object-set selection receiver other\n', encoding='utf-8')
        set_scene = scene_dir / 'set-linked.rt'
        set_valid = '\n'.join((
            'size 8 8', 'camera 0 0 3 0 0 0 0 1 0 45',
            'material base diffuse .5 .5 .5', 'material lamp light 1 1 1',
            'light-link key include @selection', 'include sub/link-sets.rt',
            'object receiver', 'sphere base 0 0 0 1',
            'object other', 'sphere base 2 0 0 1',
            'object key', 'quad lamp 0 2 0 1 0 0 0 0 1', ''))
        set_scene.write_text(set_valid,encoding='utf-8')
        valid_result=run(set_scene,'--json')
        assert valid_result.returncode==0,valid_result.stdout+valid_result.stderr
        two_sided = set_valid + ('light-link @lamps include @selection\n'
                                 'object-set lamps key key2\n'
                                 'object key2\nquad lamp 2 2 0 1 0 0 0 0 1\n')
        set_scene.write_text(two_sided,encoding='utf-8')
        two_sided_result=run(set_scene,'--json')
        assert two_sided_result.returncode==0,two_sided_result.stdout+two_sided_result.stderr
        nested = (two_sided+'light-link @all_lamps include @all_receivers\n'
                  'object-set all_lamps @lamps\n'
                  'object-set all_receivers @child receiver\n'
                  'object-set child receiver other\n')
        set_scene.write_text(nested,encoding='utf-8')
        nested_result=run(set_scene,'--json')
        assert nested_result.returncode==0,nested_result.stdout+nested_result.stderr
        (sub/'prefix-sets.rt').write_text('object-set-prefix pref_lamps key\nobject-set-prefix pref_receivers receiv\n',encoding='utf-8')
        prefixes=(two_sided+'include sub/prefix-sets.rt\n'
                  'light-link @all_prefix_lamps include @pref_receivers\n'
                  'object-set all_prefix_lamps @pref_lamps\n')
        set_scene.write_text(prefixes,encoding='utf-8')
        prefix_result=run(set_scene,'--json')
        assert prefix_result.returncode==0,prefix_result.stdout+prefix_result.stderr
        for suffix,code in (
            ('object-set-prefix empty no_such_prefix\n','empty_object_set_prefix'),
            ('object-set-prefix empty Receiver\n','empty_object_set_prefix'),
            ('object-set-prefix mixed receiv\nlight-link @mixed include receiver\n','non_light_object_set_member'),
            ('object-set-prefix selection receiv\n','duplicate_object_set'),
            ('object-set-prefix broken\n','invalid_row'),
        ):
            set_scene.write_text(two_sided+suffix,encoding='utf-8')
            invalid=run(set_scene,'--json')
            assert invalid.returncode==1,(suffix,invalid.stdout,invalid.stderr)
            assert any(item['code']==code for item in json.loads(invalid.stdout)['diagnostics']),invalid.stdout
        def chain(depth):
            return ''.join(f'object-set level{i} '+(f'@level{i+1}' if i+1<depth else 'receiver')+'\n' for i in range(depth))
        set_scene.write_text(set_valid+chain(64)+'light-link key include @level0\n',encoding='utf-8')
        depth_result=run(set_scene,'--json')
        assert depth_result.returncode==0,depth_result.stdout+depth_result.stderr
        for suffix,code in (
            (chain(65)+'light-link key include @level0\n','object_set_depth'),
            ('object-set first @second\nobject-set second @first\n','object_set_cycle'),
            ('object-set first @missing\n','unresolved_object_set_member'),
            ('object @leaf\nsphere base 3 0 0 1\nobject-set leaf receiver\nobject-set first @leaf\n','ambiguous_object_set_member'),
            ('object-set leaf receiver\nobject-set lamps2 @leaf\nlight-link @lamps2 include receiver\n','non_light_object_set_member'),
        ):
            set_scene.write_text(set_valid+suffix,encoding='utf-8')
            invalid=run(set_scene,'--json')
            assert invalid.returncode==1,(suffix,invalid.stdout,invalid.stderr)
            assert any(item['code']==code for item in json.loads(invalid.stdout)['diagnostics']),invalid.stdout
        for suffix,code in (
            ('light-link @missing include receiver\n','unresolved_light_object'),
            ('object-set mixed key receiver\nlight-link @mixed include receiver\n','non_light_object_set_member'),
            ('object @lamps\nquad lamp 4 2 0 1 0 0 0 0 1\n','ambiguous_link_light'),
        ):
            set_scene.write_text(two_sided+suffix,encoding='utf-8')
            invalid=run(set_scene,'--json')
            assert invalid.returncode==1,(suffix,invalid.stdout,invalid.stderr)
            assert any(item['code']==code for item in json.loads(invalid.stdout)['diagnostics']),invalid.stdout
        for suffix in ('light-link key include @missing\n',
                       'object-set broken receiver missing\n',
                       'object-set empty\n',
                       'object-set selection receiver\n',
                       'object-set duplicate receiver receiver\n',
                       'object @selection\nsphere base 3 0 0 1\n'):
            set_scene.write_text(set_valid+suffix,encoding='utf-8')
            invalid_result=run(set_scene,'--json')
            assert invalid_result.returncode==1,(suffix,invalid_result.stdout,invalid_result.stderr)

        bad_include = sub / "bad-defs.rt"
        bad_include.write_text("sphere not-yet-defined 0 0 0 1\n", encoding="utf-8")
        included_bad_scene = scene_dir / "included-bad.rt"
        included_bad_text = "\n".join((
            "size 8 8",
            "camera 0 0 3 0 0 0 0 1 0 45",
            "include sub/bad-defs.rt",
            ""))
        included_bad_scene.write_text(included_bad_text, encoding="utf-8")
        included_bad = run(included_bad_scene, "--json")
        included_report = json.loads(included_bad.stdout)
        unresolved = next(item for item in included_report["diagnostics"]
                          if item["code"] == "unresolved_material")
        assert unresolved["file"] == str(bad_include.resolve()) and unresolved["line"] == 1

        cycle_a = scene_dir / "cycle-a.rt"
        cycle_b = scene_dir / "cycle-b.rt"
        cycle_a.write_text("include cycle-b.rt\n", encoding="utf-8")
        cycle_b.write_text("include cycle-a.rt\n", encoding="utf-8")
        cycle_result = run(cycle_a, "--json")
        cycle_report = json.loads(cycle_result.stdout)
        cycle = next(item for item in cycle_report["diagnostics"] if item["code"] == "include_cycle")
        assert cycle["file"] == str(cycle_b.resolve()) and cycle["line"] == 1

        chain_dir = scene_dir / "chain"
        chain_dir.mkdir()
        chain_size = check_rt_scene.MAX_INCLUDE_FILES + 1
        for index in range(chain_size):
            path = chain_dir / f"{index}.rt"
            contents = f"include {index + 1}.rt\n" if index + 1 < chain_size else ""
            path.write_text(contents, encoding="utf-8")
        depth_result = run(chain_dir / "0.rt", "--json")
        depth_report = json.loads(depth_result.stdout)
        depth = next(item for item in depth_report["diagnostics"] if item["code"] == "include_depth")
        assert depth["file"] == str((chain_dir / f"{check_rt_scene.MAX_INCLUDE_FILES - 1}.rt").resolve())
        assert depth["line"] == 1

        bad = scene_dir / "bad.rt"
        bad_text = "\n".join((
            "size 8 8",
            "camera 0 0 3 0 0 0 0 1 0 45",
            "sphere absent 0 0 0 1",
            "opacity-map missing.pfm",
            "quad base 0 0 0  1 0 0  0 1 0",
            "size 8 nope",
            "totally-unknown 3",
            ""))
        bad.write_text(bad_text, encoding="utf-8")
        bad_result = run(bad, "--json")
        assert bad_result.returncode == 1
        report = json.loads(bad_result.stdout)
        diagnostics = report["diagnostics"]
        assert any(item["code"] == "unresolved_material" and item["line"] == 3 for item in diagnostics)
        assert any(item["code"] == "missing_asset" and item["line"] == 4 for item in diagnostics)
        assert any(item["code"] == "invalid_size" and item["line"] == 6 for item in diagnostics)
        assert any(item["code"] == "unknown_command" and item["line"] == 7 for item in diagnostics)

        missing_scene = run(scene_dir / "not-there.rt", "--json")
        assert missing_scene.returncode == 1
        assert json.loads(missing_scene.stdout)["diagnostics"][0]["code"] == "scene_read"

    print("check_rt_scene CLI passed: references, assets, malformed rows, JSON, and read-only behavior")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

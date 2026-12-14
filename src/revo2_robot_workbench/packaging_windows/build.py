"""Build a clean, relocatable Windows x64 distribution with a model supplied separately."""
import argparse
from pathlib import Path
from importlib.metadata import distribution
import base64, hashlib, os, shutil, subprocess, sys, tempfile, zipfile

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
NAME = '灵巧手工作台'
EXE = NAME + '.exe'
SHA = 'fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1'
MODULES = ('app camera_devices camera_picker control force_panel hand_view keyframe_table '
           'motion official_view phone_setup robot_bridge transport ui_shell vision vision_stream').split()


def check_source(version):
    app = (SRC / 'app.py').read_text(encoding='utf-8-sig')
    transport = (SRC / 'transport.py').read_text(encoding='utf-8-sig')
    if ('DEFAULT_HOST = "192.0.2.1"' not in transport.splitlines()
            or "self.settings.get('host','192.0.2.1')" not in app):
        raise ValueError('Build only from the public source with the example robot address')
    if f"VERSION = '{version}'" not in app.splitlines():
        raise ValueError('Version must match app.py')


def copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def wheel_files(out):
    info = []
    site = Path(sys.prefix) / 'Lib' / 'site-packages'
    pins = (HERE / 'requirements-build.txt').read_text(encoding='utf-8-sig')
    for pin in pins.splitlines():
        if not pin.strip() or pin.startswith('#'):
            continue
        name, expected = pin.strip().split('==')
        dist = distribution(name)
        if dist.version != expected:
            raise RuntimeError(f'Expected {pin}, found {dist.version}')
        info.append(f'{dist.metadata["Name"]}=={dist.version}')
        if not dist.files:
            raise RuntimeError(f'No installed file list for {name}')
        for f in dist.files:
            if f.is_absolute() or '..' in f.parts or '__pycache__' in f.parts:
                continue
            if f.suffix in ('.pyc', '.pyo', '.pdb', '.lib', '.exp', '.obj') or f.name in ('direct_url.json', 'RECORD'):
                continue
            src = Path(f.locate())
            if not src.resolve().is_relative_to(site):
                raise RuntimeError(f'Unexpected module source: {src}')
            digest = base64.urlsafe_b64encode(hashlib.sha256(src.read_bytes()).digest()).rstrip(b'=').decode()
            if not f.hash or f.hash.mode != 'sha256' or digest != f.hash.value:
                raise RuntimeError(f'Installed file does not match the package manifest: {f}')
            copy(src, out / 'Lib' / 'site-packages' / f)
    (out / 'versions.txt').write_text('\n'.join(info) + '\n', encoding='utf-8')


def runtime(out):
    prefix = Path(sys.base_prefix)
    out.mkdir(parents=True)
    for f in ['python310.dll','python3.dll','LICENSE.txt']:
        copy(prefix / f, out / f)
    for p in (prefix / 'DLLs').iterdir():
        if p.suffix.lower() in ('.pyd','.dll') and not p.name.startswith('_test'):
            copy(p, out / 'DLLs' / p.name)
    for tk in ('tcl8.6','tk8.6','tcl8'):
        shutil.copytree(prefix / 'tcl' / tk, out / 'tcl' / tk)
    lib = prefix / 'Lib'
    with zipfile.ZipFile(out / 'python310.zip','w',zipfile.ZIP_DEFLATED) as z:
        for p in lib.iterdir():
            if p.stem not in sys.stdlib_module_names or p.name in ('idlelib','turtledemo','ensurepip','venv'):
                continue
            for f in p.rglob('*.py') if p.is_dir() else [p]:
                if f.suffix == '.py' and not {'test', 'tests', '__pycache__'}.intersection(f.parts):
                    z.write(f, f.relative_to(lib).as_posix())
    (out / 'python310._pth').write_text('python310.zip\nDLLs\nLib\\site-packages\nstudio\n', encoding='ascii')
    wheel_files(out)


def build_exe(target, vc, sdk, version):
    vcbin = vc / 'bin' / 'Hostx64' / 'x64'
    sdkroot = sdk.parent.parent
    rc = sdkroot / 'bin' / sdk.name / 'x64' / 'rc.exe'
    link = [vc / 'lib' / 'x64'] + [sdkroot / 'Lib' / sdk.name / k / 'x64' for k in ('um','ucrt')]
    env = dict(os.environ, INCLUDE=os.pathsep.join(str(p) for p in [vc / 'include',sdk / 'um',sdk / 'ucrt',sdk / 'shared']),
               LIB=os.pathsep.join(map(str,link)))
    numbers = ','.join(version.split('.'))
    if len(version.split('.')) != 4 or not all(x.isdigit() and int(x)<=65535 for x in version.split('.')):
        raise ValueError('Use a four-part numeric version')
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        tmp = Path(tmp)
        copy(SRC / 'hand_studio.ico',tmp / 'workbench.ico')
        copy(HERE / 'launcher.cpp',tmp / 'launcher.cpp')
        (tmp / 'launcher.rc').write_text(f'''#pragma code_page(65001)
1 ICON "workbench.ico"
1 VERSIONINFO
FILEVERSION {numbers}
PRODUCTVERSION {numbers}
FILETYPE 1
BEGIN
 BLOCK "StringFileInfo"
 BEGIN
  BLOCK "080404B0"
  BEGIN
   VALUE "ProductName", "灵巧手工作台"
   VALUE "FileDescription", "灵巧手工作台 · 控制与示教"
   VALUE "FileVersion", "{version}"
   VALUE "ProductVersion", "{version}"
  END
 END
 BLOCK "VarFileInfo"
 BEGIN
  VALUE "Translation", 0x804, 1200
 END
END
''',encoding='utf-8')
        subprocess.run([rc,'/nologo','launcher.rc'],cwd=tmp,env=env,check=True)
        subprocess.run([vcbin/'cl.exe','/nologo','/utf-8','/std:c++17','/O2','/MT','/EHsc','/guard:cf',
                        'launcher.cpp','launcher.res','user32.lib','/link','/SUBSYSTEM:WINDOWS',
                        '/DYNAMICBASE','/NXCOMPAT','/OUT:workbench.exe'],env=env,cwd=tmp,check=True)
        copy(tmp / 'workbench.exe', target / EXE)


def check(folder):
    isolated = {k:v for k,v in os.environ.items() if not k.upper().startswith('PYTHON')}
    isolated['PATH'] = os.pathsep.join([os.environ['SystemRoot'] + r'\System32', os.environ['SystemRoot']])
    run = subprocess.run([folder / EXE, '--verify-package'], cwd=folder.parent, env=isolated, timeout=60)
    if run.returncode or (folder / 'data').exists():
        log = folder/'data/portable_startup_error.log'
        raise RuntimeError(log.read_text(encoding='utf8') if log.exists() else f'Failed package self-test {run.returncode}')


def main():
    cli = argparse.ArgumentParser()
    for name in ('model', 'out', 'vc', 'sdk', 'crt'):
        cli.add_argument('--'+name, type=Path, required=True)
    cli.add_argument('--version', required=True)
    args = cli.parse_args()
    if sys.version_info[:2] != (3,10) or sys.maxsize <= 2**32 or sys.platform != 'win32':
        raise SystemExit('Requires Windows and 64-bit Python 3.10')
    check_source(args.version)
    if hashlib.sha256(args.model.read_bytes()).hexdigest() != SHA:
        raise SystemExit('Wrong or incomplete hand_landmarker.task')
    args.out = args.out.resolve()
    args.out.mkdir(exist_ok=True, parents=True)
    final = args.out / f'Revo2-Desktop-{args.version}-Win64.zip'
    if final.exists():
        raise FileExistsError(final)
    with tempfile.TemporaryDirectory(dir=args.out) as temp:
        work = Path(temp)
        root = work / NAME
        root.mkdir()
        build_exe(root,args.vc,args.sdk,args.version)
        print('Building isolated runtime',flush=True)
        rt = root / '_runtime'
        runtime(rt)
        for f in args.crt.glob('*.dll'):
            copy(f,rt / f.name)
        if not (rt/'msvcp140.dll').is_file():
            raise FileNotFoundError('Missing Visual C++ x64 redistributable')
        code = rt / 'studio'
        for name in MODULES:
            copy(SRC / (name+'.py'),code / (name+'.py'))
        for name in ('hand_studio.ico','hand_studio.png','CHANGELOG.md'):
            copy(SRC / name,code / name)
        for asset in (SRC/'assets/revo2').iterdir():
            if asset.name in ('LICENSE','revo2_right.xml') or asset.suffix=='.stl':
                copy(asset,code / 'assets/revo2' / asset.name)
        copy(HERE/'start_desktop.py',code/'start_desktop.py')
        copy(args.model,code/'models/hand_landmarker.task')
        copy(HERE/'使用说明.txt',root/'使用说明.txt')
        print('Checking standalone EXE and recognition model',flush=True)
        check(root)
        output = work / final.name
        with zipfile.ZipFile(output,'x',zipfile.ZIP_DEFLATED,compresslevel=4) as z:
            for f in sorted(root.rglob('*')):
                if f.is_file():
                    rel = f.relative_to(root)
                    public_ca = rel.as_posix() == '_runtime/Lib/site-packages/certifi/cacert.pem'
                    if (rel.parts[0]=='data' or '__pycache__' in rel.parts or
                            f.suffix in ('.log','.key','.pyc') or (f.suffix == '.pem' and not public_ca)):
                        raise RuntimeError('Unexpected file ' + str(rel))
                    z.write(f, rel.as_posix())
        test = work / '解压后 测试'
        with zipfile.ZipFile(output) as z:
            z.extractall(test)
        check(test)
        output.rename(final)
    print(final,final.stat().st_size,hashlib.sha256(final.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()

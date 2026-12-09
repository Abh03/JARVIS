"""Build the standalone APK using the installed Android SDK and JDK; no Gradle needed."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
SDK = Path(os.environ['LOCALAPPDATA']) / 'Android/Sdk'
JDK = Path(r'C:\Program Files\Android\Android Studio\jbr')
TOOLS = SDK / 'build-tools/34.0.0'
ANDROID = SDK / 'platforms/android-34/android.jar'
BUILD = ROOT / 'build'
DEPS = ROOT / 'dependencies'
OUT = ROOT / 'dist'
ARTIFACTS = {
    'r8.jar': 'https://dl.google.com/dl/android/maven2/com/android/tools/r8/9.5.33/r8-9.5.33.jar',
    'vosk.aar': 'https://repo.maven.apache.org/maven2/com/alphacephei/vosk-android/0.3.75/vosk-android-0.3.75.aar',
    'jna.aar': 'https://repo.maven.apache.org/maven2/net/java/dev/jna/jna/5.18.1/jna-5.18.1.aar',
}


def run(*args, env=None):
    subprocess.run([str(a) for a in args], check=True, env=env)


def main():
    for directory in (BUILD, DEPS, OUT):
        directory.mkdir(exist_ok=True)
    lockpath = ROOT / 'dependencies.lock.json'
    lock = json.loads(lockpath.read_text()) if lockpath.exists() else {}
    for name, url in ARTIFACTS.items():
        target = DEPS / name
        if not target.exists():
            urllib.request.urlretrieve(url, target)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        if name in lock and lock[name]['sha256'] != digest:
            raise RuntimeError('Dependency checksum mismatch: ' + name)
        lock[name] = {'url': url, 'sha256': digest}
        if name.endswith('.aar'):
            directory = DEPS / target.stem
            directory.mkdir(exist_ok=True)
            with zipfile.ZipFile(target) as archive:
                archive.extractall(directory)
    lockpath.write_text(json.dumps(lock, indent=2) + '\n')
    assets = BUILD / 'assets'
    shutil.copytree(PROJECT / 'models/vosk-model-small-en-us-0.15', assets / 'model', dirs_exist_ok=True)
    classes = BUILD / 'classes'
    classes.mkdir(exist_ok=True)
    jars = [DEPS / name / 'classes.jar' for name in ('vosk', 'jna')]
    sources = sorted((ROOT / 'android/src').rglob('*.java'))
    run(JDK / 'bin/javac.exe', '-source', '8', '-target', '8', '-encoding', 'UTF-8',
        '-bootclasspath', str(ANDROID)+os.pathsep+str(TOOLS / 'core-lambda-stubs.jar'), '-classpath', os.pathsep.join(map(str, jars)),
        '-d', classes, *sources)
    appjar = BUILD / 'app.jar'
    run(JDK / 'bin/jar.exe', 'cf', appjar, '-C', classes, '.')
    dex = BUILD / 'dex'
    dex.mkdir(exist_ok=True)
    run(JDK / 'bin/java.exe', '-Xmx768m', '-XX:ActiveProcessorCount=2', '-cp', DEPS / 'r8.jar', 'com.android.tools.r8.D8',
        '--min-api', '31', '--lib', ANDROID, '--output', dex, appjar, *jars)
    unsigned = BUILD / 'unsigned.apk'
    run(TOOLS / 'aapt.exe', 'package', '-f', '-M', ROOT / 'android/AndroidManifest.xml',
        '-I', ANDROID, '-A', assets, '-F', unsigned)
    with zipfile.ZipFile(unsigned, 'a', compression=zipfile.ZIP_DEFLATED) as archive:
        for item in dex.glob('*.dex'):
            archive.write(item, item.name)
        for name in ('vosk', 'jna'):
            for item in (DEPS / name / 'jni').rglob('*.so'):
                # Include phone + emulator ABIs. extractNativeLibs=true handles older packaging.
                archive.write(item, 'lib/' + item.relative_to(DEPS / name / 'jni').as_posix())
        archive.writestr('assets/THIRD_PARTY_NOTICES.txt',
            'Vosk API 0.3.75 and vosk-model-small-en-us-0.15: Apache License 2.0.\n'
            'https://github.com/alphacep/vosk-api https://alphacephei.com/vosk/models\n'
            'JNA 5.18.1: Apache License 2.0 or LGPL 2.1+. Distributed here under Apache 2.0.\n'
            'https://github.com/java-native-access/jna\n')
        for name in ('vosk', 'jna'):
            source = DEPS / name / 'classes.jar'
            with zipfile.ZipFile(source) as dependency:
                for entry in dependency.namelist():
                    if entry.startswith('META-INF/') and any(part in entry.upper() for part in ('LICENSE', 'NOTICE', 'COPYING')) and not entry.endswith('/'):
                        archive.writestr('assets/licenses/' + name + '/' + entry.replace('/', '_'), dependency.read(entry))
        licensefile = DEPS / 'APACHE-2.0.txt'
        if not licensefile.exists():
            urllib.request.urlretrieve('https://www.apache.org/licenses/LICENSE-2.0.txt', licensefile)
        archive.write(licensefile, 'assets/licenses/APACHE-2.0.txt')
    aligned = BUILD / 'aligned.apk'
    run(TOOLS / 'zipalign.exe', '-f', '4', unsigned, aligned)
    from thin_jarvis.config import load
    from thin_jarvis.security import secure_directory
    state = secure_directory(Path(load()['service']['state_dir']) / 'mobile')
    keystore = state / 'android-signing.p12'
    passfile = state / 'android-signing-password'
    if not passfile.exists():
        import secrets
        passfile.write_text(secrets.token_urlsafe(32), encoding='ascii')
    environment = {**os.environ, 'JARVIS_SIGNING_PASSWORD': passfile.read_text().strip()}
    if not keystore.exists():
        run(JDK / 'bin/keytool.exe', '-genkeypair', '-keystore', keystore,
            '-storepass:env', 'JARVIS_SIGNING_PASSWORD', '-alias', 'jarvis-mobile',
            '-keyalg', 'RSA', '-keysize', '3072', '-validity', '10000',
            '-dname', 'CN=JARVIS Personal Companion', env=environment)
    apk = OUT / 'JARVIS-Mobile.apk'
    run(JDK / 'bin/java.exe', '-jar', TOOLS / 'lib/apksigner.jar', 'sign',
        '--ks', keystore, '--ks-pass', 'env:JARVIS_SIGNING_PASSWORD', '--out', apk, aligned, env=environment)
    run(JDK / 'bin/java.exe', '-jar', TOOLS / 'lib/apksigner.jar', 'verify', '--verbose', apk)
    (OUT / 'SHA256SUMS.txt').write_text(hashlib.sha256(apk.read_bytes()).hexdigest() + '  JARVIS-Mobile.apk\n')
    print('Built and signature-verified:', apk)


if __name__ == '__main__':
    main()

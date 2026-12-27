$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Check-Native { if ($LASTEXITCODE -ne 0) { throw "Command failed: $LASTEXITCODE" } }
$commit = '53535bdcfcbc3c7e8fef2547bf21ea7c598580e2'
$upstream = Join-Path $PSScriptRoot 'upstream-giuroll'
if (Test-Path $upstream) { throw 'Remove or move the previous upstream-giuroll directory before rebuilding.' }
git clone --no-checkout --config core.autocrlf=false https://github.com/Hagb/giuroll-hagb.git $upstream
Check-Native
git -C $upstream checkout --detach $commit
Check-Native
git -C $upstream submodule update --init --recursive
Check-Native
python vendor/giuroll/SokuMatch-giuroll-patch.py $upstream
Check-Native
rustup toolchain install nightly-2024-06-18 --profile minimal --component rust-src
Check-Native
Push-Location $upstream
try {
    $env:SOURCE_URL = 'https://github.com/Hagb/giuroll-hagb/tree/' + $commit
    $env:RUSTFLAGS = '-Clink-arg=/BREPRO -Zremap-cwd-prefix=. -Clink-arg=/PDBALTPATH:%_PDB% -Ctarget-feature=+crt-static'
    cargo +nightly-2024-06-18 build --release --target i686-win7-windows-msvc -Z build-std
    Check-Native
} finally { Pop-Location }
python scripts/pin_live_giuroll.py (Join-Path $upstream 'target/i686-win7-windows-msvc/release/giuroll.dll')
Check-Native

"""Offline signing utility. Private signing key must never be shipped."""
import argparse,base64,json,sys,zipfile,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cryptography.hazmat.primitives.serialization import load_pem_private_key,Encoding,PublicFormat
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sokurank.updater import canonical,digest_file,version,MAX_ZIP,extract_verified
def sign(zip_path,key_path):
    z=Path(zip_path);key=load_pem_private_key(Path(key_path).read_bytes(),password=None)
    if not isinstance(key,Ed25519PrivateKey):raise ValueError("Ed25519 key required")
    with zipfile.ZipFile(z) as a:
        if a.testzip():raise ValueError("invalid ZIP")
        m=json.loads(a.read("manifest.json"))
    v=m["version"];version(v)
    if not m.get("experimental") or z.name!=f"SokuMatch-Windows-EXPERIMENTAL-v{v}.zip" or z.stat().st_size>MAX_ZIP:raise ValueError("invalid experimental release")
    payload=dict(version=v,channel="experimental",file=z.name,size=z.stat().st_size,sha256=digest_file(z))
    with tempfile.TemporaryDirectory() as d:extract_verified(z,Path(d),payload)
    return {"manifest":payload,"signature":base64.b64encode(key.sign(canonical(payload))).decode()},base64.b64encode(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()
def main():
    p=argparse.ArgumentParser();p.add_argument("zip");p.add_argument("--private-key",required=True);p.add_argument("--out",required=True);a=p.parse_args()
    signed,pub=sign(a.zip,a.private_key)
    with Path(a.out).open("x",encoding="utf8") as f:json.dump(signed,f,indent=2)
    print("Public verification key:",pub)
if __name__=="__main__":main()

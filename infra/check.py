"""Local checks on the CloudFormation resource boundary and public artifact set."""
import pathlib
import re
import sys

from cfnlint.decode import decode

ROOT = pathlib.Path(__file__).resolve().parent
DIST = ROOT.parent / "frontend" / "dist-hosted"
pattern = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:AKIA|ASIA)[A-Z0-9]{16}|"
    rb"github_pat_[A-Za-z0-9_]{30,}|gh[pousr]_[a-zA-Z0-9]{30,}|"
    rb"sk-[a-zA-Z0-9_-]{24,}|postgres(?:ql)?://[^/\s]+:[^/\s]+@|"
    rb"(?i:aws_secret_access_key|aws_session_token|client_secret|private_key)\s*[:=]"
)


def require(condition, message):
    if not condition:
        sys.exit(message)


def inspect(path):
    require(not path.is_symlink(), f"Symlink rejected: {path.name}")
    if path.is_file():
        require(not pattern.search(path.read_bytes()), f"Possible credential in {path.name}")


def check():
    template, errors = decode(str(ROOT / "site.yaml"))
    require(not errors and template, "Cannot parse template")
    resources = template["Resources"]
    allowed = {"S3::Bucket", "S3::BucketPolicy", "CertificateManager::Certificate",
               "CloudFront::ResponseHeadersPolicy", "CloudFront::Distribution",
               "CloudFront::OriginAccessControl", "Route53::RecordSetGroup"}
    require(len(resources) == 7 and {r["Type"] for r in resources.values()} ==
            {"AWS::" + t for t in allowed}, "Review hosting resource changes")
    require(set(template["Parameters"]) == {"HostedZoneId", "Publish"}, "Unexpected inputs")
    require(template["Parameters"]["Publish"]["Default"] == "no" and
            resources["Apex"]["Condition"] == "PublishSite", "DNS must be opt-in")
    bucket = resources["Site"]["Properties"]
    require(list(bucket["PublicAccessBlockConfiguration"].values()) == [True]*4, "S3 public access")
    statements = resources["SitePolicy"]["Properties"]["PolicyDocument"]["Statement"]
    allow = [s for s in statements if s["Effect"] == "Allow"]
    require(len(allow) == 1 and allow[0]["Action"] == "s3:GetObject" and
            allow[0]["Principal"] == {"Service": "cloudfront.amazonaws.com"} and
            allow[0]["Condition"]["StringEquals"]["AWS:SourceArn"]["Fn::Sub"] ==
            "arn:${AWS::Partition}:cloudfront::${AWS::AccountId}:distribution/${Edge}",
            "Only this distribution may read the origin")
    behavior = resources["Edge"]["Properties"]["DistributionConfig"]["DefaultCacheBehavior"]
    require(behavior["ViewerProtocolPolicy"] == "redirect-to-https" and
            behavior["AllowedMethods"] == ["GET", "HEAD"], "Require HTTPS and read-only methods")
    for path in ROOT.rglob("*"):
        require(path.suffix not in (".env", ".pem", ".key", ".pfx", ".p12") and
                not path.name.startswith(".env"), "Unexpected local configuration")
        inspect(path)
    require((DIST / "index.html").is_file() and not DIST.is_symlink(), "Build hosted UI first")
    pages = {"index.html", "demo.html", "quickstart.html", "protocol.html", "about.html", "security.html", "how-it-works.html", "benchmarks.html",
             "developers.html", "developer-portal.html", "api-reference.html"}
    require((DIST / "openapi.json").read_bytes() == (ROOT.parent / "frontend/gateway-openapi.json").read_bytes(),
            "Published contract must match the gateway export")
    icons = list((DIST / "assets").glob("favicon-*.svg"))
    require(len(icons) == 1 and icons[0].read_bytes() == (ROOT.parent / "frontend/src/favicon.svg").read_bytes(),
            "Expected a single unmodified exchange icon")
    fallback = (DIST / "favicon.ico").read_bytes()
    require(fallback.startswith(b"\x00\x00\x01\x00\x01\x00") and
            fallback == (ROOT.parent / "frontend/src/favicon.ico").read_bytes(),
            "Expected the exchange ICO fallback")
    icon = icons[0].relative_to(DIST).as_posix()
    html = ""
    for page in pages:
        markup = (DIST / page).read_text()
        require(f'rel="icon" type="image/svg+xml" href="/{icon}"' in markup, f"Missing icon in {page}")
        html += markup
    for path in DIST.rglob("*"):
        inspect(path)
        rel = path.relative_to(DIST).as_posix()
        if rel in pages or rel in {"assets", icon, "openapi.json", "favicon.ico"}:
            continue
        require(re.fullmatch(r"assets/[\w-]+\.(js|css|woff2)", rel), f"Unexpected file: {rel}")
        if path.suffix in {".js", ".css"}:
            require("/"+rel in html, "Unreferenced asset")
    print("Minimal hosting policy and credential pattern checks passed")


if __name__ == "__main__":
    check()

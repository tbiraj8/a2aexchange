#!/bin/sh
# Use the Lightsail short-lived certificate and pin the AWS-returned host keys.
set -eu
umask 077
session=$(mktemp -d)
trap 'rm -f "$session/key" "$session/key-cert.pub" "$session/hosts" "$session/address"; rmdir "$session"' EXIT
aws lightsail get-instance-access-details --region us-east-1 --instance-name a2aexchange-workspace --protocol ssh --output json |
python3 -c '
import ipaddress, json, pathlib, sys
folder = pathlib.Path(sys.argv[1])
a = json.load(sys.stdin)["accessDetails"]
ip = str(ipaddress.IPv4Address(a["ipAddress"]))
if a["username"] != "ubuntu" or not a["hostKeys"]:
    sys.exit("Unexpected host identity")
(folder/"address").write_text(ip)
(folder/"key").write_text(a["privateKey"].strip()+"\n")
(folder/"key-cert.pub").write_text(a["certKey"].strip()+"\n")
(folder/"hosts").write_text("".join(ip+" "+k["algorithm"]+" "+k["publicKey"]+"\n" for k in a["hostKeys"]))
' "$session"
ssh -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes \
    -o UserKnownHostsFile="$session/hosts" -o ConnectTimeout=12 \
    -i "$session/key" "ubuntu@$(cat "$session/address")" "$@"

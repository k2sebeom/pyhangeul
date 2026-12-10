#!/bin/sh
# Compile hwplib + hwpxlib (from the reference submodules) and tests/oracles/Oracle.java
# into .oracles/classes. Needs a JDK (javac). Tests use it when present, skip otherwise.
set -e
[ -n "$JAVA_HOME" ] && PATH="$JAVA_HOME/bin:$PATH"
cd "$(git rev-parse --show-toplevel)"
OUT=.oracles
rm -rf "$OUT" && mkdir -p "$OUT/src" "$OUT/classes"
cp -r references/hwplib/src/main/java/. "$OUT/src/"
cp -r references/hwpxlib/src/main/java/. "$OUT/src/"
# javax.xml.bind was removed in Java 11; hwplib only uses it for Base64.
sed -i 's/import javax.xml.bind.DatatypeConverter;//; s/DatatypeConverter.parseBase64Binary(base64)/java.util.Base64.getMimeDecoder().decode(base64)/' \
    "$OUT/src/kr/dogfoot/hwplib/reader/HWPReader.java"
cp tests/oracles/Oracle.java "$OUT/src/"
find "$OUT/src" -name '*.java' > "$OUT/sources.txt"
javac -nowarn -encoding UTF-8 -d "$OUT/classes" @"$OUT/sources.txt" 2>&1 | grep -v '^Note:' || true
test -f "$OUT/classes/Oracle.class" && echo "built $OUT/classes"

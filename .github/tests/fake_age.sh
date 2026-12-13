#!/bin/sh
# Stands in for age in the memory tests: "encrypts" by putting the key on the first line, and refuses to "decrypt"
# with any other key. Only for tests; the real install uses age itself.
#   fake_age.sh -e -i KEY -o OUT   (text on standard input)      fake_age.sh -d -i KEY FILE
if [ "$1" = "-e" ]; then { printf 'FAKE-AGE %s\n' "$(cat "$3")"; cat; } > "$5"
else head -n 1 "$4" | grep -q -x "FAKE-AGE $(cat "$3")" || exit 1; tail -n +2 "$4"
fi

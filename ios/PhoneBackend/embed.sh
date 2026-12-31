#!/bin/bash
# Copies Python's library into the app and makes each compiled module a signed framework, as iOS requires, with the script
# that comes with the Python download. A build without signing (CODE_SIGNING_ALLOWED=NO) signs them ad hoc; a signed build
# uses the app's own identity and stops when it has none, because App Store Connect refuses an ad hoc signature.
set -eo pipefail
support=PhoneBackend/build/Python.xcframework
if [ "${CODE_SIGNING_ALLOWED:-NO}" = YES ] && [ -z "${EXPANDED_CODE_SIGN_IDENTITY:-}" ]; then
  echo "error: this build is signed, but there is no identity to sign Python's modules with."
  exit 1
fi
export EXPANDED_CODE_SIGN_IDENTITY="${EXPANDED_CODE_SIGN_IDENTITY:--}"
export EXPANDED_CODE_SIGN_IDENTITY_NAME="${EXPANDED_CODE_SIGN_IDENTITY_NAME:-ad hoc}"
# shellcheck disable=SC1090
source "$PROJECT_DIR/$support/build/utils.sh"
install_python "$support"

#!/bin/bash
# Copies Python's library into the app and makes each compiled module a signed framework, as iOS requires, with the script
# that comes with the Python download. A build without signing (CODE_SIGNING_ALLOWED=NO) signs them ad hoc.
set -eo pipefail
support=PhoneBackend/build/Python.xcframework
export EXPANDED_CODE_SIGN_IDENTITY="${EXPANDED_CODE_SIGN_IDENTITY:--}"
export EXPANDED_CODE_SIGN_IDENTITY_NAME="${EXPANDED_CODE_SIGN_IDENTITY_NAME:-ad hoc}"
# shellcheck disable=SC1090
source "$PROJECT_DIR/$support/build/utils.sh"
install_python "$support"

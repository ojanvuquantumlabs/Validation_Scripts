#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EXT_DIR="${OJANVU_EXTERNAL_DIR:-$REPO_DIR/external_benchmarks}"
mkdir -p "$EXT_DIR"

clone_if_missing() {
  local name="$1"
  local url="$2"
  if [ -d "$EXT_DIR/$name/.git" ] || [ -d "$EXT_DIR/$name" ]; then
    echo "[OK] $name already exists in $EXT_DIR/$name"
  else
    echo "[CLONE] $name <- $url"
    git clone --depth 1 "$url" "$EXT_DIR/$name"
  fi
}

clone_if_missing "SP800-90B_EntropyAssessment" "https://github.com/usnistgov/SP800-90B_EntropyAssessment.git"
EA_CPP="$EXT_DIR/SP800-90B_EntropyAssessment/cpp"
if [ ! -x "$EA_CPP/ea_non_iid" ] || [ ! -x "$EA_CPP/ea_iid" ]; then
  echo "[BUILD] Compiling NIST SP 800-90B C++ binaries..."
  if [ "$(uname -s)" = "Darwin" ]; then
    BREW_PREFIX="$(brew --prefix 2>/dev/null || echo /opt/homebrew)"
    for pkg in libdivsufsort jsoncpp libomp openssl@3; do
      if [ ! -d "$BREW_PREFIX/opt/$pkg" ]; then
        echo "[ERROR] Missing Homebrew package '$pkg'. Run:" >&2
        echo "  brew install libdivsufsort jsoncpp libomp openssl@3" >&2
        exit 1
      fi
    done
    make -C "$EA_CPP" \
      ARCH="$(uname -m)" \
      CXX=clang++ \
      CXXFLAGS="-std=c++11 -O2 -Xpreprocessor -fopenmp -I$BREW_PREFIX/opt/libomp/include -I$BREW_PREFIX/opt/jsoncpp/include -I$BREW_PREFIX/opt/libdivsufsort/include -I$BREW_PREFIX/opt/openssl@3/include" \
      LIB="-lbz2 -lpthread -L$BREW_PREFIX/opt/libdivsufsort/lib -ldivsufsort -ldivsufsort64 -L$BREW_PREFIX/opt/libomp/lib -lomp" \
      SHARED_LIB="-L$BREW_PREFIX/opt/jsoncpp/lib -ljsoncpp -L$BREW_PREFIX/opt/openssl@3/lib -lcrypto" \
      non_iid iid
  else
    make -C "$EA_CPP" non_iid iid
  fi
fi

clone_if_missing "QASMBench" "https://github.com/pnnl/QASMBench.git"
clone_if_missing "QC-App-Oriented-Benchmarks" "https://github.com/SRI-International/QC-App-Oriented-Benchmarks.git"
clone_if_missing "mqt-bench" "https://github.com/munich-quantum-toolkit/bench.git"
clone_if_missing "qscore" "https://github.com/TNO-Quantum/qscore.git"
clone_if_missing "qubo-benchmark" "https://github.com/ml-uhh/qubo-benchmark.git"

QOBLIB_DIR="$EXT_DIR/QOBLIB"
if [ -d "$QOBLIB_DIR/07-independentset" ]; then
  echo "[OK] QOBLIB (07-independentset) already exists in $QOBLIB_DIR"
else
  echo "[CLONE] QOBLIB (sparse: 07-independentset) <- https://github.com/ZIB-AOPT/QOBLIB.git"
  rm -rf "$QOBLIB_DIR"
  git clone --depth 1 --filter=blob:none --sparse "https://github.com/ZIB-AOPT/QOBLIB.git" "$QOBLIB_DIR"
  git -C "$QOBLIB_DIR" sparse-checkout set 07-independentset
fi

echo "[DONE] External benchmark suites ready in $EXT_DIR"

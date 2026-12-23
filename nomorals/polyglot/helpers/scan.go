// nomorals.tool/1 helper (Go): tool "scan_text", args {text}.
// STATUS: source-complete, NOT built/verified on hosts without a Go
// toolchain (detect via nomorals.polyglot.toolchain; provision plan
// there). Semantics mirror hotpath.py exactly (FNV-1a/64, token regex
// [A-Za-z0-9_]+ lowercased). Build: go build -o polyglot-scan-go scan.go
package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"regexp"
	"strconv"
	"strings"
)

type Req struct {
	Contract string `json:"contract"`
	ID       string `json:"id"`
	Tool     string `json:"tool"`
	Args     struct {
		Text string `json:"text"`
	} `json:"args"`
}

var tok = regexp.MustCompile(`[A-Za-z0-9_]+`)

func main() {
	line, _ := bufio.NewReader(os.Stdin).ReadString('\n')
	var req Req
	if err := json.Unmarshal([]byte(line), &req); err != nil {
		os.Exit(2)
	}
	impl := map[string]string{"language": "go", "name": "polyglot-scan"}
	if req.Contract != "nomorals.tool/1" || req.Tool != "scan_text" {
		out, _ := json.Marshal(map[string]any{"contract": "nomorals.tool/1",
			"id": req.ID, "ok": false, "impl": impl,
			"error": map[string]string{"code": "unknown_tool", "message": req.Tool}})
		fmt.Println(string(out))
		return
	}
	data := []byte(req.Args.Text)
	tokens := tok.FindAllString(req.Args.Text, -1)
	uniq := map[uint64]bool{}
	var checksum uint64
	maxlen := 0
	for _, t := range tokens {
		h := uint64(1469598103934665603)
		for _, b := range []byte(strings.ToLower(t)) {
			h = (h ^ uint64(b)) * 1099511628211
		}
		checksum += h
		if h == 0 {
			h = 1
		}
		uniq[h] = true
		if len(t) > maxlen {
			maxlen = len(t)
		}
	}
	lines := strings.Count(req.Args.Text, "\n")
	if len(data) > 0 && data[len(data)-1] != '\n' {
		lines++
	}
	out, _ := json.Marshal(map[string]any{"contract": "nomorals.tool/1",
		"id": req.ID, "ok": true, "impl": impl,
		"result": map[string]any{"tokens": len(tokens),
			"unique_tokens": len(uniq),
			"checksum":      strconv.FormatUint(checksum, 10),
			"lines":         lines, "nbytes": len(data),
			"max_token_len": maxlen}})
	fmt.Println(string(out))
}

package main

import (
	"fmt"
	"os"
	"os/exec"
	"runtime"
	"sort"
	"strings"
)

const oauthRedirect = "http://127.0.0.1:33418/hoplita/oauth/callback"

func readHidden(readLine func() string) string {
	if runtime.GOOS != "windows" {
		off := exec.Command("stty", "-echo")
		off.Stdin = os.Stdin
		if off.Run() == nil {
			defer func() {
				on := exec.Command("stty", "echo")
				on.Stdin = os.Stdin
				_ = on.Run()
				fmt.Println()
			}()
		}
	}
	return readLine()
}

func pasteSignIn(r map[string]interface{}, readLine func() string) string {
	fmt.Println(tr("cli.signin_open", "url", mStr(r, "url"), "redirect", mStr(r, "redirect")))
	fmt.Print(tr("cli.signin_paste"))
	got := strings.TrimSpace(readLine())
	if got == "" {
		fmt.Println(tr("cli.signin_cancel"))
	}
	return got
}

func errLine(r map[string]interface{}) {
	fmt.Println("❌ " + mStr(r, "error"))
}

func googleCommand(cfg Config, arg string, readLine func() string) {
	parts := strings.Fields(arg)
	sub := ""
	if len(parts) > 0 {
		sub = strings.ToLower(parts[0])
	}
	rest := strings.TrimSpace(strings.TrimPrefix(arg, firstWord(arg)))
	switch sub {
	case "":
		googleShow(cfg)
	case "client":
		fmt.Println(tr("cli.g_client_hint", "redirect", oauthRedirect))
		fmt.Print(tr("cfg.mcp_client_id") + ": ")
		id := strings.TrimSpace(readLine())
		fmt.Print(tr("cfg.mcp_client_secret") + ": ")
		secret := strings.TrimSpace(readHidden(readLine))
		if id == "" || secret == "" {
			fmt.Println(tr("cli.signin_cancel"))
			return
		}
		r := postMap(cfg, "/agent/google/client",
			map[string]interface{}{"client_id": id, "client_secret": secret}, 30)
		if r["ok"] != true {
			errLine(r)
			return
		}
		fmt.Println(tr("cli.g_client_ok", "id", mStr(r, "client_id")))
	case "products":
		var want []string
		for _, p := range strings.FieldsFunc(rest, func(c rune) bool { return c == ',' || c == ' ' }) {
			want = append(want, strings.ToLower(p))
		}
		r := postMap(cfg, "/agent/google/products", map[string]interface{}{"products": want}, 120)
		if r["ok"] != true {
			errLine(r)
			return
		}
		googlePrint(r)
	case "add", "signin":
		r := postMap(cfg, "/agent/google/sign_in", map[string]interface{}{}, 30)
		if r["ok"] != true {
			errLine(r)
			return
		}
		got := pasteSignIn(r, readLine)
		if got == "" {
			return
		}
		r = postMap(cfg, "/agent/google/code", map[string]interface{}{"url": got}, 180)
		if r["ok"] != true {
			errLine(r)
			return
		}
		fmt.Println(tr("cli.g_account_ok", "email", mStr(r, "email")))
		googlePrint(r)
	case "default", "remove":
		if rest == "" {
			fmt.Println(tr("cli.g_usage"))
			return
		}
		r := postMap(cfg, "/agent/google/"+sub, map[string]interface{}{"email": rest}, 60)
		if r["ok"] != true {
			errLine(r)
			return
		}
		googlePrint(r)
	default:
		fmt.Println(tr("cli.g_usage"))
	}
}

func googleShow(cfg Config) {
	var st map[string]interface{}
	if err := getJSON(cfg, "/agent/google", &st); err != nil {
		fmt.Println("❌", err)
		return
	}
	googlePrint(st)
}

func googlePrint(st map[string]interface{}) {
	if st["client"] != true {
		fmt.Println(tr("cli.g_no_client"))
	} else {
		fmt.Println(tr("cli.g_client", "id", mStr(st, "client_id")))
	}
	var accounts []string
	if raw, ok := st["accounts"].([]interface{}); ok {
		for i, a := range raw {
			s := fmt.Sprint(a)
			if i == 0 && len(raw) > 1 {
				s += " ★"
			}
			accounts = append(accounts, s)
		}
	}
	if len(accounts) == 0 {
		fmt.Println(tr("cli.g_accounts", "list", "—"))
	} else {
		fmt.Println(tr("cli.g_accounts", "list", strings.Join(accounts, ", ")))
	}
	prods := mMap(st, "products")
	names := make([]string, 0, len(prods))
	for k := range prods {
		names = append(names, k)
	}
	sort.Strings(names)
	for _, k := range names {
		p, _ := prods[k].(map[string]interface{})
		mark := "·"
		if p["on"] == true {
			mark = "✓"
		}
		line := fmt.Sprintf("  %s %-9s", mark, k)
		if p["on"] == true {
			if s := mStr(p, "state"); s != "" {
				line += " " + s
			}
			if n := mStr(p, "tools"); n != "" && n != "0" {
				line += " · " + n + " tools"
			}
			if e := mStr(p, "error"); e != "" {
				line += " · " + truncate(e, 120)
			}
		}
		fmt.Println(line)
	}
}

func mcpCommand(cfg Config, arg string, readLine func() string) {
	parts := strings.Fields(arg)
	sub := ""
	if len(parts) > 0 {
		sub = strings.ToLower(parts[0])
	}
	switch {
	case sub == "":
		mcpShow(cfg)
	case sub == "add" && len(parts) >= 3:
		payload := map[string]interface{}{"name": parts[1], "value": parts[2]}
		own := false
		for _, p := range parts[3:] {
			if p == "--client" {
				own = true
			} else if p == "--insecure" {
				payload["insecure"] = true
			} else {
				payload["key"] = p
			}
		}
		if own {
			fmt.Println(tr("cli.g_client_hint", "redirect", oauthRedirect))
			fmt.Print(tr("cfg.mcp_client_id") + ": ")
			payload["client_id"] = strings.TrimSpace(readLine())
			fmt.Print(tr("cfg.mcp_client_secret") + ": ")
			payload["client_secret"] = strings.TrimSpace(readHidden(readLine))
		}
		r := postMap(cfg, "/agent/mcp_ext/save", payload, 120)
		if r["ok"] != true {
			errLine(r)
			return
		}
		if r["sign_in"] == true || mStr(r, "state") == "sign_in" {
			mcpSignIn(cfg, parts[1], readLine)
			return
		}
		mcpShow(cfg)
	case (sub == "signin" || sub == "signout" || sub == "remove") && len(parts) == 2:
		name := strings.ToLower(parts[1])
		switch sub {
		case "signin":
			mcpSignIn(cfg, name, readLine)
		case "signout":
			r := postMap(cfg, "/agent/mcp_ext/sign_out", map[string]interface{}{"name": name}, 60)
			if r["ok"] != true {
				errLine(r)
				return
			}
			fmt.Println(tr("cli.mcp_signed_out", "name", name))
		case "remove":
			r := postMap(cfg, "/agent/mcp_ext/remove", map[string]interface{}{"name": name}, 60)
			if r["ok"] != true {
				errLine(r)
				return
			}
			fmt.Println(tr("cli.mcp_removed", "name", name))
		}
	default:
		fmt.Println(tr("cli.mcp_usage"))
	}
}

func mcpSignIn(cfg Config, name string, readLine func() string) {
	r := postMap(cfg, "/agent/mcp_ext/sign_in", map[string]interface{}{"name": name}, 90)
	if r["ok"] != true {
		errLine(r)
		return
	}
	if r["connected"] == true {
		fmt.Println(tr("cli.mcp_connected", "name", name, "n", mStr(r, "tools")))
		return
	}
	got := pasteSignIn(r, readLine)
	if got == "" {
		return
	}
	r = postMap(cfg, "/agent/mcp_ext/code", map[string]interface{}{"name": name, "url": got}, 90)
	if r["ok"] != true {
		if mStr(r, "error") == "" {
			r["error"] = mStr(r, "state")
		}
		errLine(r)
		return
	}
	fmt.Println(tr("cli.mcp_connected", "name", name, "n", mStr(r, "tools")))
}

func mcpShow(cfg Config) {
	var st struct {
		Servers map[string]map[string]interface{} `json:"servers"`
	}
	if err := getJSON(cfg, "/agent/mcp_ext", &st); err != nil {
		fmt.Println("❌", err)
		return
	}
	if len(st.Servers) == 0 {
		fmt.Println(tr("cli.mcp_none"))
		return
	}
	names := make([]string, 0, len(st.Servers))
	for k := range st.Servers {
		names = append(names, k)
	}
	sort.Strings(names)
	for _, k := range names {
		s := st.Servers[k]
		state := mStr(s, "state")
		if state == "" {
			state = "stdio"
			if s["connected"] != true {
				state = "down"
			}
		}
		line := fmt.Sprintf("  %-16s %-10s %s tools", k, state, mStr(s, "tools"))
		if s["insecure"] == true {
			line += " · " + tr("cfg.mcp_insecure_tag")
		}
		if s["sign_in"] == true {
			line += " · " + tr("cli.mcp_needs_signin", "name", k)
		} else if e := mStr(s, "error"); e != "" {
			line += " · " + truncate(e, 120)
		}
		fmt.Println(line)
	}
}

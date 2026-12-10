package main

import (
	"encoding/json"
	"fmt"
	"strings"
)

func getJSON(cfg Config, path string, out interface{}) error {
	r, err := httpClient(15).Get(cfg.MCPURL + path)
	if err != nil {
		return err
	}
	defer r.Body.Close()
	if r.StatusCode != 200 {
		return fmt.Errorf("%s HTTP %d", path, r.StatusCode)
	}
	return json.NewDecoder(r.Body).Decode(out)
}

func postMap(cfg Config, path string, payload interface{}, timeoutS int) map[string]interface{} {
	body, status, err := postJSON(httpClient(timeoutS), cfg.MCPURL+path, payload, nil)
	out := map[string]interface{}{}
	if err != nil {
		return map[string]interface{}{"ok": false, "error": err.Error()}
	}
	if status != 200 {
		return map[string]interface{}{"ok": false,
			"error": fmt.Sprintf("%s HTTP %d: %s", path, status, truncate(string(body), 160))}
	}
	if json.Unmarshal(body, &out) != nil {
		return map[string]interface{}{"ok": false, "error": truncate(string(body), 160)}
	}
	return out
}

func mStr(m map[string]interface{}, k string) string {
	switch v := m[k].(type) {
	case string:
		return v
	case nil:
		return ""
	default:
		return fmt.Sprint(v)
	}
}

func mMap(m map[string]interface{}, k string) map[string]interface{} {
	v, _ := m[k].(map[string]interface{})
	if v == nil {
		return map[string]interface{}{}
	}
	return v
}

func sessionTitle(history []Message) string {
	for _, m := range history {
		if m.Role == "user" {
			if s, ok := m.Content.(string); ok && strings.TrimSpace(s) != "" {
				return "CLI: " + truncate(strings.Join(strings.Fields(s), " "), 60)
			}
		}
	}
	return "CLI"
}

func lastAssistantText(history []Message) string {
	for i := len(history) - 1; i >= 0; i-- {
		if history[i].Role == "assistant" {
			if s, ok := history[i].Content.(string); ok && strings.TrimSpace(s) != "" {
				return s
			}
		}
	}
	return ""
}

func lastUserText(history []Message) string {
	for i := len(history) - 1; i >= 0; i-- {
		if history[i].Role == "user" {
			if s, ok := history[i].Content.(string); ok {
				return s
			}
		}
	}
	return ""
}

func reviewCommand(cfg Config, arg string, history []Message) {
	parts := strings.Fields(arg)
	sub := ""
	if len(parts) > 0 {
		sub = strings.ToLower(parts[0])
	}
	rest := strings.TrimSpace(strings.TrimPrefix(arg, firstWord(arg)))
	switch sub {
	case "":
		reviewShow(cfg)
	case "add":
		if len(history) == 0 {
			fmt.Println(tr("review.nothing"))
			return
		}
		r := postMap(cfg, "/review/conversation", map[string]interface{}{
			"messages": history, "note": rest, "title": sessionTitle(history)}, 30)
		if r["ok"] != true {
			fmt.Println(tr("review.mark_fail", "err", mStr(r, "error")))
			return
		}
		fmt.Println(tr("cli.rv_queued"))
	case "bad":

		reply := lastAssistantText(history)
		if reply == "" {
			fmt.Println(tr("review.nothing"))
			return
		}
		postMap(cfg, "/feedback", map[string]interface{}{
			"goal": lastUserText(history), "result": reply, "feedback": "fail",
			"note": rest, "tags": []string{"cli"},
			"steps": []map[string]interface{}{{"step": 1, "action": "reply",
				"detail": truncate(reply, 200)}}}, 15)
		r := postMap(cfg, "/review/turn", map[string]interface{}{
			"messages": history, "note": rest, "title": sessionTitle(history)}, 30)
		if r["ok"] != true {
			fmt.Println(tr("review.mark_fail", "err", mStr(r, "error")))
			return
		}
		fmt.Println(tr("rate.thanks_bad"))
		fmt.Println(tr("cli.rv_queued"))
	case "now":
		payload := map[string]interface{}{}
		if rest != "" {
			payload["item"] = rest
		}
		r := postMap(cfg, "/review/now", payload, 15)
		if r["started"] != true {
			why := mStr(r, "error")
			if why == "" {
				why = mStr(r, "why")
			}
			fmt.Println(tr("review.now_fail", "err", why))
			return
		}
		fmt.Println(tr("cli.rv_started"))
	case "apply", "dismiss":
		if rest == "" {
			fmt.Println(tr("cli.rv_usage"))
			return
		}
		item, finding := findingByID(cfg, rest)
		if item == "" {
			fmt.Println(tr("review.decide_fail", "err", tr("cli.rv_no_such", "id", rest)))
			return
		}
		r := postMap(cfg, "/review/decide", map[string]interface{}{
			"item": item, "finding": finding, "action": sub}, 60)
		if r["ok"] != true {
			fmt.Println(tr("review.decide_fail", "err", mStr(r, "error")))
			return
		}
		fmt.Println("✓ " + mStr(r, "state"))
	case "remove":
		if rest == "" {
			fmt.Println(tr("cli.rv_usage"))
			return
		}
		r := postMap(cfg, "/review/remove", map[string]interface{}{"item": rest}, 15)
		if r["ok"] != true {
			fmt.Println(tr("review.decide_fail", "err", mStr(r, "error")))
			return
		}
		fmt.Println("✓")
	default:
		fmt.Println(tr("cli.rv_usage"))
	}
}

func firstWord(s string) string {
	f := strings.Fields(s)
	if len(f) == 0 {
		return ""
	}
	return f[0]
}

func findingByID(cfg Config, id string) (string, string) {
	var out struct {
		Proposals []map[string]interface{} `json:"proposals"`
	}
	if getJSON(cfg, "/review/proposals", &out) != nil {
		return "", ""
	}
	item, finding, n := "", "", 0
	for _, p := range out.Proposals {
		if strings.HasPrefix(mStr(p, "id"), id) {
			item, finding, n = mStr(p, "item"), mStr(p, "id"), n+1
		}
	}
	if n != 1 {
		return "", ""
	}
	return item, finding
}

func reviewShow(cfg Config) {
	var st map[string]interface{}
	if err := getJSON(cfg, "/review/status", &st); err != nil {
		fmt.Println(tr("review.decide_fail", "err", err.Error()))
		return
	}
	counts := mMap(st, "counts")
	line := tr("review.queue_counts", "queued", mStr(counts, "queued"), "done", mStr(counts, "done"))
	if mStr(counts, "queued") == "" {
		line = tr("review.queue_counts", "queued", "0", "done", mStr(counts, "done"))
	}
	if b, ok := st["busy"].(map[string]interface{}); ok && b != nil {
		line += " · " + tr("review.stage_"+mStr(b, "stage"))
	} else if st["enabled"] == true {
		line += " · " + tr("review.idle_after", "n", mStr(st, "idle_minutes"))
	}
	fmt.Println("🔍 " + line)

	var its struct {
		Items []map[string]interface{} `json:"items"`
	}
	if getJSON(cfg, "/review/items", &its) == nil {
		for i, it := range its.Items {
			if i == 8 {
				break
			}
			state := mStr(it, "state")
			extra := ""
			if state == "done" {
				kept, dropped := 0, 0
				if fs, ok := it["findings"].([]interface{}); ok {
					for _, f := range fs {
						if fm, _ := f.(map[string]interface{}); mStr(fm, "state") == "dropped" {
							dropped++
						} else {
							kept++
						}
					}
				}
				extra = " · " + tr("review.done_counts", "kept", fmt.Sprint(kept),
					"dropped", fmt.Sprint(dropped))
			} else if e := mStr(it, "error"); e != "" {
				extra = " · " + truncate(e, 120)
			}
			fmt.Printf("  %s  %s · %s%s\n", mStr(it, "uuid"), mStr(it, "title"),
				tr("review.state_"+state), extra)
		}
	}
	var pr struct {
		Proposals []map[string]interface{} `json:"proposals"`
	}
	if getJSON(cfg, "/review/proposals", &pr) != nil || len(pr.Proposals) == 0 {
		fmt.Println(tr("review.no_proposals"))
		return
	}
	for _, p := range pr.Proposals {
		kind := mStr(p, "kind")
		fmt.Printf("\n[%s] %s · %s\n", mStr(p, "id"), tr("review.kind_"+kind), mStr(p, "title"))
		if w := mStr(p, "what"); w != "" {
			fmt.Println("  " + w)
		}
		if q := mStr(p, "quote"); q != "" {
			fmt.Println("  " + tr("review.your_words", "q", q))
		}
		if c := mStr(p, "cause"); c != "" {
			fmt.Println("  " + tr("review.cause", "c", c))
		}
		fix := mMap(p, "fix")
		switch kind {
		case "lesson":
			fmt.Println("  " + tr("review.fix_lesson", "x", mStr(fix, "text")))
		case "skill":
			fmt.Println("  " + tr("review.fix_skill", "x", mStr(fix, "title")))
			fmt.Println(indent(mStr(fix, "content"), "    "))
		default:
			if r := mStr(fix, "report"); r != "" {
				fmt.Println("  " + r)
			}
		}
		chk := mMap(p, "check")
		switch mStr(chk, "state") {
		case "better":
			fmt.Println("  " + tr("review.check_better", "std", score(chk["standard"]),
				"cand", score(chk["candidate"])))
		case "unverified":
			fmt.Println("  " + tr("review.check_unverified", "why", mStr(chk, "why")))
		case "not_applicable":
			fmt.Println("  " + tr("review.check_na"))
		}
	}
	fmt.Println("\n" + tr("cli.rv_decide_hint"))
}

func score(v interface{}) string {
	if f, ok := v.(float64); ok {
		return fmt.Sprintf("%.2f", f)
	}
	return "?"
}

func indent(s, pre string) string {
	lines := strings.Split(strings.TrimRight(s, "\n"), "\n")
	for i := range lines {
		lines[i] = pre + lines[i]
	}
	return strings.Join(lines, "\n")
}

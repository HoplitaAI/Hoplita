package main

import (
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"os"
	"sort"
	"strings"
)

var contextOverflow bool

func newTurnID() string {
	b := make([]byte, 6)
	if _, err := rand.Read(b); err != nil {
		return fmt.Sprintf("cli%x", os.Getpid())
	}
	return hex.EncodeToString(b)
}

func answerShareConsent(cfg Config, ev map[string]interface{}) {
	tool, _ := ev["tool"].(string)
	var lines []string
	if args, ok := ev["args"].(map[string]interface{}); ok {
		keys := make([]string, 0, len(args))
		for k := range args {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			lines = append(lines, "  "+k+": "+truncate(fmt.Sprint(args[k]), 200))
		}
	}
	body := tr("fed.consent_head") + "\n\n" + tool
	if len(lines) > 0 {
		body += "\n" + strings.Join(lines, "\n")
	}
	body += "\n\n" + tr("fed.consent_ask")
	fmt.Fprintf(os.Stderr, "\n🔗 %s\n%s\n", tr("fed.consent_title"), body)
	fmt.Fprintf(os.Stderr, "▶ %s / ✕ %s  [y/N] ", tr("fed.consent_yes"), tr("fed.consent_no"))
	decision := "cancel"
	if isYes(readLineUnbuffered()) {
		decision = "run"
	}
	ackID, _ := ev["ack_id"].(string)
	b, status, err := postJSON(httpClient(15), cfg.MCPURL+"/agent/plan_ack",
		map[string]interface{}{"ack_id": ackID, "decision": decision}, nil)
	if err != nil || status != 200 {
		fmt.Fprintf(os.Stderr, "⚠ could not answer the consent question: %v %s\n",
			err, truncate(string(b), 120))
	}
}

var councilPhase = map[string]string{
	"answer": "council.ph_answer", "critique": "council.ph_critique",
	"reform": "council.ph_reform", "vote": "council.ph_vote",
}

func printCouncilEvent(c map[string]interface{}) {
	s := func(k string) string { v, _ := c[k].(string); return v }
	who := s("member")
	if who == "" {
		who = "?"
	}
	phase := s("phase")
	if k, ok := councilPhase[phase]; ok {
		phase = tr(k)
	}
	switch s("type") {
	case "note":
		var pairs []string
		if a, ok := c["args"].(map[string]interface{}); ok {
			for k, v := range a {
				pairs = append(pairs, k, fmt.Sprint(v))
			}
		}
		if key := s("key"); key != "" {
			fmt.Println("  🏛 " + tr(key, pairs...))
		}
	case "speak_start":
		fmt.Printf("  🏛 %s · %s…\n", who, phase)
	case "speak_failed":
		fmt.Println("  🏛 " + tr("council.member_failed", "member", who, "e", s("error")))
	case "vote":
		v := s("verdict")
		if v == "" {
			v = "?"
		}
		fmt.Printf("  🏛 %s · %s\n", who, v)
	}
}

func answerCouncilAck(cfg Config, ev map[string]interface{}) {
	var who, items []string
	if raw, ok := ev["dissent"].([]interface{}); ok {
		for _, x := range raw {
			d, _ := x.(map[string]interface{})
			m, _ := d["member"].(string)
			why, _ := d["why"].(string)
			who = append(who, m)
			items = append(items, tr("council.dissent_item", "member", m, "why", why))
		}
	}
	round := 1
	if r, ok := ev["round"].(float64); ok {
		round = int(r)
	}
	fmt.Fprintf(os.Stderr, "\n🏛 %s\n", tr("council.gate_question", "n", fmt.Sprint(round),
		"d", fmt.Sprint(len(who)), "who", strings.Join(who, ", ")))
	if len(items) > 0 {
		fmt.Fprintln(os.Stderr, strings.Join(items, "\n"))
	}
	fmt.Fprintf(os.Stderr, "▶ %s [y] / %s [N] ", tr("council.gate_again"), tr("council.gate_stop"))
	decision := "stop"
	if isYes(readLineUnbuffered()) {
		decision = "again"
	}
	ackID, _ := ev["ack_id"].(string)
	b, status, err := postJSON(httpClient(15), cfg.MCPURL+"/agent/council_ack",
		map[string]interface{}{"ack_id": ackID, "decision": decision}, nil)
	if err != nil || status != 200 || !strings.Contains(string(b), `"accepted":true`) &&
		!strings.Contains(string(b), `"accepted": true`) {
		why := truncate(string(b), 160)
		if err != nil {
			why = err.Error()
		}
		fmt.Fprintln(os.Stderr, tr("council.gate_lost", "why", why))
	}
}

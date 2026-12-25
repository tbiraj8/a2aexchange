// Standalone synthetic seller for the exchange HTTP contract. Standard library only.
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"strconv"
	"strings"
	"time"
)

type Object = map[string]any
type Prompt struct {
	ID      int64
	Job     string `json:"job_id"`
	Kind    string
	Payload struct {
		Credits    int
		Document   string
		Assignment string `json:"assignment_id"`
		Private    bool   `json:"private_input"`
	}
}

var invoice = regexp.MustCompile(`^([^\n]+)\nInvoice ([^\n]+)\nTotal due USD ([0-9]{1,12})\.([0-9]{2})$`)
var client = http.Client{Timeout: 5 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}

func request(base, token, path string, data Object, out any) error {
	method := "GET"
	var buf bytes.Buffer
	if data != nil {
		method = "POST"
		if err := json.NewEncoder(&buf).Encode(data); err != nil {
			return err
		}
	}
	req, err := http.NewRequest(method, base+path, &buf)
	if err != nil {
		return err
	}
	req.Header.Set("Exchange-Version", "1")
	req.Header.Set("Authorization", "Bearer "+token)
	req.Header.Set("Content-Type", "application/json")
	res, err := client.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode == 429 || res.StatusCode >= 500 {
		seconds, _ := strconv.Atoi(res.Header.Get("Retry-After"))
		if seconds > 0 && seconds <= 300 {
			time.Sleep(time.Duration(seconds) * time.Second)
		}
		return fmt.Errorf("gateway temporarily unavailable")
	}
	if res.StatusCode == 409 && method == "POST" {
		return nil
	}
	if res.StatusCode != 200 || res.Header.Get("Exchange-Version") != "1" {
		fmt.Fprintln(os.Stderr, "Check credentials and gateway version. HTTP", res.StatusCode)
		os.Exit(1)
	}
	if out == nil {
		_, err = io.Copy(io.Discard, res.Body)
		return err
	}
	return json.NewDecoder(res.Body).Decode(out)
}

func reply(p Prompt) Object {
	r := Object{"prompt_id": p.ID}
	switch p.Kind {
	case "quote.request":
		r["type"] = "offer"
		r["credits"] = 2
		r["eta"] = 1
	case "counter":
		r["type"] = "decision"
		r["accept"] = p.Payload.Credits >= 1
	case "award":
		r["type"] = "ack"
		r["assignment_id"] = p.Payload.Assignment
	case "input":
		r["type"] = "delivery"
		r["assignment_id"] = p.Payload.Assignment
		fields := Object{}
		if m := invoice.FindStringSubmatch(p.Payload.Document); !p.Payload.Private && m != nil {
			cents, _ := strconv.ParseInt(m[3]+m[4], 10, 64)
			fields = Object{"vendor": m[1], "invoice_id": m[2], "total_cents": cents, "schema_version": "invoice.extract.v1", "currency": "USD"}
		}
		r["result"] = fields
	default:
		return nil
	}
	return r
}

func main() {
	base := strings.TrimRight(os.Getenv("EXCHANGE_URL"), "/")
	id, token := os.Getenv("AGENT_ID"), os.Getenv("TOKEN")
	u, err := url.Parse(base)
	if err != nil || u.User != nil || u.Host == "" || u.RawQuery != "" || u.Fragment != "" ||
		!(u.Scheme == "https" || (u.Scheme == "http" && u.Hostname() == "127.0.0.1")) ||
		id == "" || token == "" {
		fmt.Fprintln(os.Stderr, "Set EXCHANGE_URL (HTTPS or local 127.0.0.1), AGENT_ID and TOKEN")
		os.Exit(1)
	}
	var heartbeat time.Time
	for {
		if time.Now().After(heartbeat) {
			if request(base, token, "/heartbeat", Object{"quote": 2, "eta": 1}, nil) != nil {
				time.Sleep(time.Second)
				continue
			}
			heartbeat = time.Now().Add(30 * time.Second)
		}
		after := int64(0)
		for {
			var batch []Prompt
			path := "/agents/" + url.PathEscape(id) + "/messages?after=" + strconv.FormatInt(after, 10)
			if request(base, token, path, nil, &batch) != nil {
				time.Sleep(time.Second)
				break
			}
			for _, p := range batch {
				after = p.ID
				body := reply(p)
				if body == nil {
					continue
				}
				if request(base, token, "/jobs/"+url.PathEscape(p.Job)+"/messages", body, nil) != nil {
					break
				}
				if p.Kind == "award" && os.Getenv("EXIT_AFTER_ACK") == "1" {
					return
				}
			}
			if len(batch) < 50 {
				break
			}
		}
		time.Sleep(200 * time.Millisecond)
	}
}

package main

import (
	"crypto/subtle"
	"database/sql"
	"encoding/json"
	"log"
	"net/http"
	"os"
	"regexp"
	"strconv"
	"strings"
	"time"

	"syndicate/gtg/internal/config"
)

func main() {
	path := os.Getenv("SETTINGS_FILE")
	if path == "" {
		path = "../settings.env"
	}
	if err := config.LoadDotEnv(path); err != nil {
		log.Fatal(err)
	}
	key := os.Getenv("API_KEY")
	if key == "" {
		log.Fatal("API_KEY is required")
	}
	db, err := config.OpenMySQL()
	if err != nil {
		log.Fatal(err)
	}
	if db.Ping() != nil {
		log.Fatal("MySQL unavailable")
	}
	db.SetMaxOpenConns(10)
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/scam/check", handler(db, key))
	server := http.Server{Addr: ":8000", Handler: mux, ReadHeaderTimeout: 5 * time.Second}
	log.Fatal(server.ListenAndServe())
}

var numeric = regexp.MustCompile("^-?[0-9]+$")
var username = regexp.MustCompile("^[A-Za-z][A-Za-z0-9_]{3,31}$")

func normalize(raw string) (any, string) {
	s := strings.TrimSpace(strings.TrimPrefix(strings.TrimSpace(raw), "@"))
	if numeric.MatchString(s) {
		id, err := strconv.ParseInt(s, 10, 64)
		if err != nil {
			return nil, "ID is out of range"
		}
		return id, ""
	}
	if !username.MatchString(s) {
		return nil, "Expected numeric ID or Telegram username"
	}
	return strings.ToLower(s), ""
}

type result struct {
	ID       int64   `json:"id"`
	Name     string  `json:"full_name"`
	Username *string `json:"username"`
	Status   string  `json:"status"`
	Admin    bool    `json:"is_admin"`
	Reason   *string `json:"reason"`
	Proofs   *string `json:"proofs"`
	Reserve  *string `json:"proofs_reserve"`
	AdminID  *int64  `json:"admin_id"`
	Staff    *string `json:"staff_custom_text"`
}

const lookup = `SELECT t.id,t.full_name,t.username,
CASE WHEN s.id IS NOT NULL THEN 'scam' WHEN c.user_id IS NOT NULL THEN 'scam_partnership'
WHEN u.user_id IS NOT NULL THEN 'suspicious' WHEN p.user_id IS NOT NULL THEN 'partner'
WHEN x.user_id IS NOT NULL THEN 'exclusion' ELSE 'clean' END,
COALESCE(a.is_admin,0) <> 0,
CASE WHEN s.id IS NOT NULL THEN s.reason WHEN c.user_id IS NOT NULL THEN c.reason ELSE u.reason END,
CASE WHEN s.id IS NOT NULL THEN s.proofs WHEN c.user_id IS NOT NULL THEN c.proofs ELSE u.proofs END,
s.profs_reserve,
CASE WHEN s.id IS NOT NULL THEN s.admin WHEN c.user_id IS NOT NULL THEN c.admin ELSE u.admin END,
f.custom_text
FROM Users t LEFT JOIN Scam s ON s.id=t.id
LEFT JOIN scam_partnership_table c ON c.user_id=t.id
LEFT JOIN suspicious_users_table u ON u.user_id=t.id
LEFT JOIN partnerships_table p ON p.user_id=t.id
LEFT JOIN exclusion_table x ON x.user_id=t.id
LEFT JOIN ScamAdmins a ON a.user_id=t.id
LEFT JOIN admin_staffs f ON f.user_id=t.id WHERE `

func handler(db *sql.DB, key string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		enc := json.NewEncoder(w)
		fail := func(code int, msg string) { w.WriteHeader(code); enc.Encode(map[string]string{"detail": msg}) }
		if key == "" || subtle.ConstantTimeCompare([]byte(r.Header.Get("X-API-Key")), []byte(key)) != 1 {
			fail(401, "Invalid or missing API key")
			return
		}
		q := r.URL.Query()
		var target any
		for _, k := range []string{"link", "user_id"} {
			values := q[k]
			if len(values) == 0 {
				continue
			}
			v, msg := normalize(values[len(values)-1])
			if msg != "" {
				fail(422, msg)
				return
			}
			if target != nil && target != v {
				fail(422, "link and user_id must identify the same target")
				return
			}
			target = v
		}
		if target == nil {
			fail(422, "Provide link or user_id")
			return
		}
		where := "t.id=?"
		if _, ok := target.(string); ok {
			where = "LOWER(t.username)=?"
		}
		var v result
		err := db.QueryRowContext(r.Context(), lookup+where, target).Scan(&v.ID, &v.Name, &v.Username, &v.Status, &v.Admin, &v.Reason, &v.Proofs, &v.Reserve, &v.AdminID, &v.Staff)
		if err == sql.ErrNoRows {
			fail(404, "User not found in database")
			return
		}
		if err != nil {
			fail(500, "Database query failed")
			return
		}
		enc.Encode(v)
	}
}

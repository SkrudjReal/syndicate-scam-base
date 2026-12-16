package main

import (
	"database/sql"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
)

func TestValidation(t *testing.T) {
	for _, c := range []struct {
		key, q string
		code   int
	}{
		{"", "link=42", 401}, {"wrong", "", 401}, {"test", "", 422}, {"test", "link=9223372036854775808", 422}, {"test", "link=@bad", 422}, {"test", "link=1&user_id=2", 422},
	} {
		r := httptest.NewRequest("GET", "/api/scam/check?"+c.q, nil)
		r.Header.Set("X-API-Key", c.key)
		w := httptest.NewRecorder()
		handler(nil, "test")(w, r)
		if w.Code != c.code {
			t.Fatal(c.q, w.Code)
		}
	}
}

func TestLookup(t *testing.T) {
	sock := os.Getenv("SYNDICATE_TEST_SOCKET")
	if sock == "" {
		t.Skip("requires isolated MySQL")
	}
	db, err := sql.Open("mysql", "root@unix("+sock+")/syndicate_test")
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	db.SetMaxOpenConns(1)
	schema, err := os.ReadFile("../../internal/bot/testdata/schema.sql")
	if err != nil {
		t.Fatal(err)
	}
	for _, s := range strings.Split(string(schema)+`
 INSERT INTO Users VALUES(42,'Example','Example'),(43,'Other',NULL);
 INSERT INTO ScamAdmins(user_id,is_admin) VALUES(42,1);
 INSERT INTO admin_staffs(user_id,custom_text) VALUES(42,'staff');
 INSERT INTO partnerships_table VALUES(42);
 INSERT INTO Scam(id,reason,admin,proofs,profs_reserve) VALUES(42,'reason',7,'proof','backup');`, ";") {
		if strings.TrimSpace(s) != "" {
			if _, err = db.Exec(s); err != nil {
				t.Fatal(err)
			}
		}
	}
	for q, want := range map[string]string{
		"link=@EXAMPLE&user_id=example": `{"id":42,"full_name":"Example","username":"Example","status":"scam","is_admin":true,"reason":"reason","proofs":"proof","proofs_reserve":"backup","admin_id":7,"staff_custom_text":"staff"}`,
		"user_id=42&user_id=@43":        `{"id":43,"full_name":"Other","username":null,"status":"clean","is_admin":false,"reason":null,"proofs":null,"proofs_reserve":null,"admin_id":null,"staff_custom_text":null}`,
		"link=404":                      `{"detail":"User not found in database"}`,
	} {
		r := httptest.NewRequest("GET", "/api/scam/check?"+q, nil)
		r.Header.Set("X-API-Key", "test")
		w := httptest.NewRecorder()
		handler(db, "test")(w, r)
		if strings.TrimSpace(w.Body.String()) != want {
			t.Fatal(q, w.Code, w.Body.String())
		}
	}
}

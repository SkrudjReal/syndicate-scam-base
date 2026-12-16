package config

import (
	"database/sql"
	"os"
	"time"

	"github.com/go-sql-driver/mysql"
)

func OpenMySQL() (*sql.DB, error) {
	d := mysql.NewConfig()
	d.Net = "tcp"
	d.Addr = os.Getenv("ip") + ":3306"
	d.DBName = os.Getenv("db")
	d.User = os.Getenv("user")
	d.Passwd = os.Getenv("password")
	d.Timeout = 5 * time.Second
	d.ReadTimeout = 8 * time.Second
	d.ParseTime = true
	return sql.Open("mysql", d.FormatDSN())
}

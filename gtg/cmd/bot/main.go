package main

import (
	"context"
	"database/sql"
	"fmt"
	"github.com/go-sql-driver/mysql"
	"log/slog"
	"os"
	"os/signal"
	"strconv"
	"syndicate/gtg/internal/bot"
	"syndicate/gtg/internal/cache"
	"syndicate/gtg/internal/config"
	"syndicate/gtg/internal/observability"
	"syscall"
	"time"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := run(ctx); err != nil {
		slog.Error("startup failed", "error", err)
		os.Exit(1)
	}
}
func run(ctx context.Context) error {
	mode := os.Getenv("SYNDICATE_MODE")
	probe, _ := strconv.ParseInt(os.Getenv("PROBE_USER_ID"), 10, 64)
	if mode == "live" {
		if os.Getenv("PROBE_USER_ID") != "" {
			return fmt.Errorf("live and probe modes are mutually exclusive")
		}
	} else if mode != "" && mode != "probe" || probe <= 0 {
		return fmt.Errorf("set PROBE_USER_ID for restricted migration tests")
	} else {
		os.Setenv("SYNDICATE_MODE", "probe")
	}
	if err := config.LoadDotEnv(os.Getenv("SETTINGS_FILE")); err != nil {
		return err
	}
	if err := config.LoadDotEnv("runtime.env"); err != nil {
		return err
	}
	for k, src := range map[string]string{"BOT_TOKEN": "TOKEN", "TG_API_ID": "API_ID", "TG_API_HASH": "API_HASH", "BOT_ADMIN_IDS": "ADMIN_ID"} {
		if os.Getenv(k) == "" {
			os.Setenv(k, os.Getenv(src))
		}
	}
	cfg, err := config.Load()
	if err != nil {
		return err
	}
	if mode == "live" {
		for _, key := range []string{"ADMIN_CHAT_ID", "REPORT_CHAT_ID", "REPORT_TOPIC_ID", "GARANT_CHAT_ID", "GLOBAL_CHAT_ID", "COMMAND_LOG_CHAT_ID", "RESERVE_CHAT_ID"} {
			if id, err := strconv.ParseInt(os.Getenv(key), 10, 64); err != nil || id == 0 {
				return fmt.Errorf("missing or invalid %s", key)
			}
		}
		if len(cfg.AdminIDs) == 0 || os.Getenv("TRACKED_CHATS") == "" || os.Getenv("GARANT_IDS") == "" {
			return fmt.Errorf("missing live administration settings")
		}
	}
	d := mysql.NewConfig()
	d.Net = "tcp"
	d.Addr = os.Getenv("ip") + ":3306"
	d.DBName = os.Getenv("db")
	d.User = os.Getenv("user")
	d.Passwd = os.Getenv("password")
	d.Timeout = 5 * time.Second
	d.ReadTimeout = 8 * time.Second
	d.ParseTime = true
	db, err := sql.Open("mysql", d.FormatDSN())
	if err != nil {
		return err
	}
	defer db.Close()
	db.SetMaxOpenConns(10)
	if err = db.PingContext(ctx); err != nil {
		return fmt.Errorf("MySQL unavailable")
	}
	var store cache.Store = cache.NewMemory(cfg.ThrottleCacheSize)
	if probe == 0 && os.Getenv("REDIS_IP") != "" {
		store, err = cache.NewRedis(ctx, os.Getenv("REDIS_IP")+":6379", cfg.RedisPass, cfg.RedisDB)
		if err != nil {
			return err
		}
		cfg.CacheDriver = "redis"
	}
	defer store.Close()
	engine := bot.NewEngine(cfg, slog.Default(), db, probe, store, observability.NewMetrics("syndicate"))
	return engine.Run(ctx)
}

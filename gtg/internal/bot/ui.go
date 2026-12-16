package bot

import (
	"embed"
	"encoding/json"
	"strings"
	"syndicate/gtg/internal/rich"
)

//go:embed assets/*
var assets embed.FS

func asset(name string) string {
	b, err := assets.ReadFile("assets/" + name)
	if err != nil {
		panic(err)
	}
	return string(b)
}

var icons = rich.DefaultIcons
var uiIcons = strings.NewReplacer(
	"⚙️", icons.Settings.HTML(), "🛡", icons.Shield.HTML(), "🔑", icons.Lock.HTML(),
	"🛠", icons.Command.HTML(), "🤖", icons.Bot.HTML(), "👤", icons.User.HTML(),
	"📌", icons.Info.HTML(), "📊", rich.PickWhite("статистика").HTML(),
)

func init() {
	if err := json.Unmarshal([]byte(asset("messages.json")), &messages); err != nil {
		panic(err)
	}
	help = uiIcons.Replace(help)
	if err := json.Unmarshal([]byte(asset("quotes.json")), &quotes); err != nil {
		panic(err)
	}
}

var quotes []string

var messages map[string]string

// Substitute once so user input cannot inject another template field.
func message(key string, fields ...string) string {
	pairs := []string{"{{mention}}", "{mention}"}
	for i := 0; i < len(fields); i += 2 {
		pairs = append(pairs, "{"+fields[i]+"}", fields[i+1])
	}
	return strings.NewReplacer(pairs...).Replace(themed(messages[key]))
}

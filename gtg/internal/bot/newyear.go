package bot

import (
	"regexp"
	"strconv"
	"strings"
	"time"

	"syndicate/gtg/internal/rich"
)

// Telegram custom emoji from ChristmasIcons, MerryChristmasEmoji and ChristmasThemeEmoji.
var (
	tree      = rich.CustomEmoji{ID: 5438542608173383432, Fallback: "🎄"}
	snow      = rich.CustomEmoji{ID: 5438629456707075929, Fallback: "❄️"}
	snowman   = rich.CustomEmoji{ID: 5438460728916853504, Fallback: "⛄️"}
	parcel    = rich.CustomEmoji{ID: 5204334545419124784, Fallback: "🎁"}
	santa     = rich.CustomEmoji{ID: 5203988525673889760, Fallback: "🎅"}
	reindeer  = rich.CustomEmoji{ID: 5201912024950391643, Fallback: "🦌"}
	candle    = rich.CustomEmoji{ID: 5204266422942844817, Fallback: "🕯"}
	bow       = rich.CustomEmoji{ID: 5203984947966134040, Fallback: "🎀"}
	home      = rich.CustomEmoji{ID: 5204181485669597563, Fallback: "🏡"}
	sleigh    = rich.CustomEmoji{ID: 5206636961422394815, Fallback: "🛷"}
	bell      = rich.CustomEmoji{ID: 5206464681694217071, Fallback: "🔔"}
	toast     = rich.CustomEmoji{ID: 5208585111343219666, Fallback: "🥂"}
	star      = rich.CustomEmoji{ID: 5208918679978259574, Fallback: "🌟"}
	flag      = rich.CustomEmoji{ID: 5208929739519051795, Fallback: "🚩"}
	approve   = rich.CustomEmoji{ID: 5440910346334255336, Fallback: "👍"}
	ornament  = rich.CustomEmoji{ID: 5456145097844340698, Fallback: "🔴"}
	light     = rich.CustomEmoji{ID: 5256106411917592822, Fallback: "💡"}
	fireworks = rich.CustomEmoji{ID: 5197576684961808524, Fallback: "🎆"}
	wave      = rich.CustomEmoji{ID: 5204046675236109418, Fallback: "👋"}
	heart     = rich.CustomEmoji{ID: 5204123529380906530, Fallback: "❤️"}
	elf       = rich.CustomEmoji{ID: 5206472571549140887, Fallback: "🧝"}
	garland   = rich.CustomEmoji{ID: 4907080580417456371, Fallback: "💡"}
)

func newYearActive(now time.Time) bool {
	return !now.Before(time.Date(2026, 12, 15, 0, 0, 0, 0, moscow)) && now.Before(time.Date(2027, 1, 15, 0, 0, 0, 0, moscow))
}

// Match the meaning of the original artwork, including separate warning and success states.
var newYearIcons = map[int64]rich.CustomEmoji{
	5348442887317122089: bell, 5258500400918587241: candle, 5316598530905753046: star,
	5454350746407419714: flag, 6138879610386912023: approve, 5350353688202339507: bow,
	5350448452360758866: snow, 5348069530105046198: bow, 6136304347996229631: tree,
	5348558911563655592: heart, 5195033767969839232: sleigh, 5264842521426542874: approve,
	6136645776421426803: flag, 5348449183739180542: candle, 5348039246290644036: bow,
	6136330530116867116: bell, 5447644880824181073: ornament, 5348465225442028247: candle,
	5350660864263350280: bow, 5350727663889708002: snow, 5231012545799666522: light,
	5388795032775968174: wave, 5305267075739037458: toast,
	6204060364783488260: santa,
	icons.Settings.ID:   tree, icons.Shield.ID: bell, icons.Lock.ID: star, icons.Command.ID: parcel,
	icons.Bot.ID: elf, icons.User.ID: snowman, icons.Info.ID: snow, icons.Edit.ID: candle,
	icons.Folder.ID: bow, icons.Group.ID: home, icons.Search.ID: light, icons.Link.ID: garland,
	icons.Check.ID: approve, icons.Warning.ID: flag, icons.Back.ID: reindeer, icons.List.ID: tree, icons.Close.ID: ornament,
}

func themedIcon(icon rich.CustomEmoji) rich.CustomEmoji {
	if newYearActive(time.Now()) {
		if next, ok := newYearIcons[icon.ID]; ok {
			return next
		}
	}
	return icon
}

var templateEmoji = regexp.MustCompile(`<tg-emoji emoji-id="[0-9]+">[^<]+</tg-emoji>|📊|📡|🔎|📢|📃|🆔️|ℹ️|❓|✅|❌`)
var winterSymbols = strings.NewReplacer(
	"📊", fireworks.HTML(), "📡", garland.HTML(), "🔎", light.HTML(), "📢", bell.HTML(),
	"📃", tree.HTML(), "🆔️", snowman.HTML(), "ℹ️", snow.HTML(), "❓", snow.HTML(),
	"✅", approve.HTML(), "❌", flag.HTML(),
)

// Apply only to bot-owned templates, before inserting names, reasons and user HTML.
func themed(template string) string {
	if !newYearActive(time.Now()) {
		return template
	}
	return winterTemplate(template)
}
func winterTemplate(template string) string {
	return templateEmoji.ReplaceAllStringFunc(template, func(tag string) string {
		if tag[0] != '<' {
			return winterSymbols.Replace(tag)
		}
		_, tail, _ := strings.Cut(tag, `"`)
		digits, _, _ := strings.Cut(tail, `"`)
		id, _ := strconv.ParseInt(digits, 10, 64)
		if emoji, ok := newYearIcons[id]; ok {
			return emoji.HTML()
		}
		return tag
	})
}

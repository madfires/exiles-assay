<p align="center">
  <img src="docs/banner.jpg" alt="Exile's Assay. Price check for Path of Exile 2 items. Press Ctrl+C and hear what it's worth.">
</p>

<p align="center">
  <a href="https://github.com/madfires/exiles-assay/releases/latest"><b>Download for Windows</b></a>
  &nbsp;·&nbsp; <a href="MANUAL.md">Manual</a>
  &nbsp;·&nbsp; <a href="https://github.com/madfires/exiles-assay/issues">Report a problem</a>
</p>

**Exile's Assay is a free price checker for Path of Exile 2 (PoE 2) on Windows.** Hover an item in the game and press **Ctrl+C**. A sound tells you whether to vendor it, sell it or take a closer look, and a card shows the price and what makes it worth that much. You don't have to open the trade site for every drop.

<p align="center">
  <img src="docs/popup.jpg" alt="The price card over a dungeon floor: 4.0 divine for a pair of boots, with each stat and how much it adds">
  <br><sub>The card is the app's own. The item is made up, and so is the dungeon.</sub>
</p>

## How it works

![1. Hover an item. 2. Press Ctrl+C. 3. Hear and see what it is worth.](docs/how-it-works.jpg)

You don't have to look away from the fight, because every answer has its own sound:

| | Sound | What it means |
| :-: | --- | --- |
| <img src="assets/art/seal_vendor.png" width="56" alt="Grey seal"> | **Click** | Vendor it. |
| <img src="assets/art/seal_market.png" width="56" alt="Copper seal"> | **Beep** | Worth a few exalted. List it. A quiet beep means: probably cheap, but look before you vendor it. |
| <img src="assets/art/seal_treasure.png" width="56" alt="Gold seal"> | **Chime** | Valuable. Take a closer look before you name a price. |
| <img src="assets/art/seal_craft.png" width="56" alt="Green seal"> | **Anvil** | One more craft may pay off. This part is work in progress. |

You can change every limit and the volume.

## What else it does

<table>
  <tr>
    <td width="25%" align="center" valign="top"><img src="docs/tile-similar.jpg" width="100%" alt="Magnifying glass"><br><b>Find similar</b><br>Shows what to enter in the game's market to find items like yours.</td>
    <td width="25%" align="center" valign="top"><img src="docs/tile-learning.jpg" width="100%" alt="Open book"><br><b>Learning</b><br>Copy priced items like yours, and the app adjusts its price for them. You turn it on and off.</td>
    <td width="25%" align="center" valign="top"><img src="docs/tile-shop.jpg" width="100%" alt="Market stall"><br><b>My shop</b><br>Remembers what you put up for sale. Mark items as sold or not, and similar ones get better prices.</td>
    <td width="25%" align="center" valign="top"><img src="docs/tile-local.jpg" width="100%" alt="Padlock"><br><b>On your PC</b><br>Items are priced on your PC. The app sends nothing about you or your items.</td>
  </tr>
</table>

There is also a tier list of the best stat combinations, a ledger of everything you checked, and a clipboard that holds several items at once.

![The tier list, with prices of the best stat combinations](docs/tier-list.jpg)

## How good are the prices?

They are estimates. These are the results on trade listings the app had not seen:

- **Rare items of a kind it knows:** about 80 of 100 prices were within half to double the asking price.
- **Kinds of items it has no listings of:** about 60 of 100.
- **"1 ex or less"** is only said when the app is quite sure. At most 1 of 100 items listed for 10 exalted or more got that label.

Of the rares that really sold for 1 to 5 divine, 85 of 100 chimed and about 4 of 100 would have been vendored. The app was tuned on those sales, so see that as its best case.

The card shows how accurate prices like this one were. An asking price is not a sale, so compare on trade before you sell something big. The app knows about 18,800 trade listings from 22 to 25 December 2026, stats and asking prices only.

## Start

1. Download **Exiles-Assay-x.y.z.zip** from the [latest release](https://github.com/madfires/exiles-assay/releases/latest).
2. Right-click the zip and choose **Extract All**. Don't start it from inside the zip.
3. Double-click **Exile's Assay.exe**. There is nothing to install.
4. Set the game to **Windowed Fullscreen**, or the card can stay hidden behind it.
5. Check your league in **Settings**.

Windows may warn you, because the program isn't signed. If you trust it, choose **More info**, then **Run anyway**. The whole source code is on this page if you want to check it first.

It needs Windows 10 or 11 (64 bit) and the game in English. It doesn't price jewels, waystones, tablets, gems or currency.

**To update,** copy the folder `app\user` from the old version into the new one. The app tells you when a new version is out.

## What it does on your PC

- It reads the clipboard, and only acts on Path of Exile 2 items and pages of listings.
- It doesn't touch the game or its memory, and it presses no keys.
- It never contacts the trade site. **Search trade** opens your own browser.
- Once an hour it gets exchange rates and unique prices from this page. They come from [poe.ninja](https://poe.ninja), which is asked once for everybody.
- Once a day it asks GitHub whether there is a new version. It installs nothing by itself. You can turn both off.

## Questions

**What is a quick way to price check items in Path of Exile 2?**
Hover the item and press Ctrl+C. Exile's Assay shows a price at once, because it works the price out on your PC and doesn't search the trade site first. When an item looks valuable, press **Search trade** on the card to compare it with live listings.

**How is this different from a trade search?**
A trade search shows what similar items are listed for right now. This app gives an instant estimate, so you can sort many drops quickly and only look up the few that matter. For an expensive item, the live listings have the last word.

**Which items can it price?**
Rare, magic (blue) and unique weapons, armour, rings, amulets and belts, and some white bases that people craft on. It doesn't price jewels, waystones, tablets, gems or currency.

**Does it read the game or press keys for me?**
No. It reads only what you copy to the clipboard.

**Is it free?**
Yes. There are no ads, and you don't need an account.

## Run it from the source

You need Python 3.10 to 3.15. Download the source code and double-click **START.cmd**. The first start downloads the interface library (about 80 MB) into the same folder.

```
.venv\Scripts\python -m unittest discover -s tests
```

## Credits

Made by madfires, with data and tools from Path of Building Community, NeverSink, poe.ninja, poe2way.com, poexile.tools, poe2fun.com and Qt. The details are in [THIRD-PARTY.txt](THIRD-PARTY.txt). The background pictures on this page were made with Gemini.

The source is here so that everybody can see what the app does. It has no open-source licence yet, so please ask before you reuse it.

This product isn't affiliated with or endorsed by Grinding Gear Games in any way.

# VERIFIKASI - fUSD Reserve Verifier v0.1.0

Catatan verifikasi build, 5 Desember 2026. Semua angka di sini berasal
dari pengecekan live langsung (tool ini sendiri, spike 5 Des, dan probing
pra-build koordinator). Tidak ada angka yang dikarang. Tidak ada seed
atau password di dokumen ini.

## 1. Pengecekan live oleh tool ini (5 Des 2026, 09:27:52 UTC)

Perintah (dijalankan dari repo ini, forwarder sudah berjalan):

```sh
fusd-reserve-verifier verify \
  --daemon-address http://127.0.0.1:11050 \
  --wallet-file <spike>/reserve-tracking.wallet \
  --wallet-password-file <spike>/wallet-password.txt \
  --simplewallet-bin <spike>/zano-linux-x64-cli-2.2.3.609-2ae520c/simplewallet \
  --data-dir <repo>/data
```

Durasi total 15,1 detik: dashboard 1,0 dtk, supply 0,5 dtk, reserve
11,5 dtk (termasuk start wallet RPC + dump 4,6 dtk). Exit 0. Satu
record tersimpan di `data/history.jsonl`; laporan di `data/report.html`.

### Dashboard (stempel "Last updated: 12/05/2026, 9:26:57 AM")

- Coverage tampil 0.68x, hitung ulang tool 0.6797x
- Reserves $3.754.591,44 (1.584.729,98 ZANO x $2,369)
- Minted 12.000.000, held 6.475.795, circulating 5.524.205

### Chain

- Minted (daemon `get_asset_info`): current_supply 120.000.000.000
  atomic, decimal_point 4, ticker fUSD, full_name Freedom Dollar,
  jadi 12.000.000 fUSD persis.
- Reserve ZANO (wallet RPC `getbalance`): total 1.577.497,937979561159,
  unlocked 1.572.411,937979561159. Total sama persis dengan bacaan
  probing 09:17 UTC; unlocked 3.043,00 lebih rendah dari spike 09:08
  UTC (1.575.454,94), yaitu reward PoS yang belum matang.
- Reserve fUSD (`dump_transfers`): 960 entri terurai, 16 output fUSD
  unspent, total persis 6.300.004,3286 fUSD, 0 output fUSD spent,
  944 output aset lain diabaikan. File dump terpotong di akhir (tanpa
  kurung tutup array), sesuai temuan spike; parser menandainya
  truncated=True dan memakai 960 entri yang terurai.
- Circulating (chain): 12.000.000 - 6.300.004,3286 = 5.699.995,6714.
- Coverage (chain): (1.577.497,94 x $2,369) / 5.699.995,6714 = 0,6556x.
- Break-even ZANO (chain): $3,61. Shortfall (chain): $1.962.903,06.
- Status (chain coverage): CRITICAL, di bawah 1,00x, sama dengan
  kesimpulan dashboard.

### Perbandingan dashboard vs chain

| Figure | Dashboard | Chain | Selisih | Status |
| --- | --- | --- | --- | --- |
| Minted fUSD | 12.000.000 | 12.000.000 | 0 | COCOK |
| fUSD held | 6.475.795 | 6.300.004,3286 | -175.790,67 (-2,71%) | COCOK |
| Circulating fUSD | 5.524.205 | 5.699.995,6714 | +175.790,67 (+3,18%) | COCOK |
| Reserve ZANO | 1.584.729,98 | 1.577.497,94 | -7.232,04 (-0,46%) | COCOK |
| Coverage | 0,6797x | 0,6556x | -0,0241 | SELISIH |

### Mengurai SELISIH coverage (bukan bukti dashboard salah)

Selisih coverage -0,0241 melewati ambang 0,02, tapi sepenuhnya
dijelaskan oleh kedua batas bawah yang bertumpuk, bukan oleh kesalahan
dashboard:

1. Bila circulating chain diganti angka dashboard (5.524.205) dan
   reserve ZANO tetap angka chain, coverage chain menjadi
   3.737.092,62 / 5.524.205 = 0,6765x, hanya 0,003 di bawah dashboard
   (di dalam ambang). Jadi hampir seluruh selisih berasal dari gap
   held fUSD (+175.791 di circulating chain).
2. Gap held itu sendiri sudah dijelaskan: angka held dashboard mencakup
   Freedom Swap balance (tooltip dashboard 4 Des: reserve 6.300.004 +
   Freedom Swap 107.982; selisih hari ini 175.791 konsisten dengan
   porsi itu yang bertambah), sementara tracking wallet hanya melihat
   reserve. Tooltip pemisah itu tidak bisa di-parse dari HTML statis,
   jadi verifier membandingkan terhadap total held dan melaporkan
   gap-nya.
3. Sisa selisih ZANO (-0,46%) adalah batas bawah scan dari timestamp
   restore, sesuai temuan spike.

Kesimpulan yang berdiri dari kedua sumber: cadangan di bawah
circulating (keduanya CRITICAL). Tidak ada angka yang saling
bertentangan di luar penjelasan di atas.

### Cross-check harga (saat run yang sama)

- CoinGecko ZANO: $2,37 (+0,04% vs dashboard), dalam batas 2%.
- Freedom Swap: ZANO $2,37, fUSD buy/sell vs USD 1,002 / 0,998,
  emergency stop false. API ini bekerja saat run ini (berbeda dengan
  v1 fUSD Watch 4 Des, saat API ini HTTP 522).

## 2. Keputusan desain dan alasannya

### Supply leg: daemon utama, Explorer fallback saja

Daemon RPC `get_asset_info` membaca chain langsung tanpa perantara dan
terbukti live (current_supply 120.000.000.000, 4 desimal). Explorer API
`get_asset_supply` saat probing mengembalikan "Internal server error"
(GET) dan "Server misconfiguration" (POST), jadi hanya fallback bila
daemon gagal. Bila keduanya gagal, `verify` gagal dengan jelas, bukan
menebak. Flag `--supply-source {auto,daemon,explorer}`, default auto.

### Reserve ZANO: wallet RPC getbalance, port 11212

Daemon 11211, wallet RPC 11212 (koreksi dari catatan awal yang menulis
11211 untuk wallet). `getbalance` tanpa params terbukti live dan cocok
persis dengan `balance` CLI. Dipakai angka `balance` (total), bukan
`unlocked`, karena reward PoS yang belum matang tetap bagian dari
cadangan; `unlocked` hanya mengecualikan reward yang baru masuk.

### Reserve fUSD: analisis dump_transfers, bukan getbalance

`getbalance` (RPC maupun CLI `balance`, bahkan setelah
`add_custom_asset_id`) tidak pernah menampilkan baris fUSD, walau
output-nya ada di database wallet. Method RPC `get_transfers` dan
`refresh` TIDAK ADA di build ini (-32601); `get_recent_txs_and_info`
ada tapi tidak mengekspos key image / status spent per output, dan
paging 32 ribu transfer lebih berat daripada membaca file dump lokal.
Jalurnya: simplewallet non-interaktif via stdin pipe
"dump_transfers\nexit\n", refresh saat startup, lalu parse file.

### Parser dump tahan terhadap file terpotong

File dump asli terpotong di akhir (JSON tidak tertutup). Parser
mendekode entry-by-entry dengan `json.JSONDecoder().raw_decode` dalam
loop, melewati whitespace/koma dulu (raw_decode tidak melewati
whitespace), berhenti di decode error pertama, dan menandai
truncated=True bila kurung tutup array `]` tidak ditemukan. Tervalidasi
pada file asli spike: 16 output, total persis 6.300.004,3286 fUSD.
Satu temuan baru saat build: simplewallet menulis dump_transfers.txt
di sebelah BINARY simplewallet, bukan di working directory proses.
Run pertama build gagal karena itu (file dicari di temp dir); run kedua
berhasil setelah tool mencari di kedua lokasi. Perilaku ini
didokumentasikan di README dan di docstring `dump.py`.

### Lifecycle wallet: RPC dulu, dump sesudahnya

Tool mengecek apakah wallet RPC sudah merespons. Bila belum dan
--wallet-file + --wallet-password-file + --simplewallet-bin diberikan,
tool men-start simplewallet RPC subprocess, menunggu port (poll s.d.
60 dtk), memanggil getbalance, lalu menghentikannya bersih dengan
SIGTERM supaya wallet tersimpan. Dump CLI dijalankan terpisah SETELAH
RPC berhenti, karena file wallet terkunci saat RPC jalan. Bila RPC
sudah berjalan saat tool dipanggil, tool memakainya untuk ZANO dan
melewati dump dengan catatan yang jelas (bukan gagal diam-diam).

### Restore: hanya bila wallet file belum ada

Bila --wallet-file tidak ada dan seed tersedia (--tracking-seed-file /
--tracking-seed / env FUSD_TRACKING_SEED / --seed-from-page yang
mengambil seed dari halaman verify-reserves), tool menjalankan
`simplewallet --restore-wallet` dengan seed via stdin, disertai
peringatan bahwa scan awal ~33 menit. Restore penuh dari nol TIDAK
diuji ulang di test (sudah terbukti di spike: restore 08:30:52Z,
"Tracking wallet restored", lalu refresh 32 mnt 33 dtk, 812.708 blok);
test hanya menguji konstruksi perintah dengan subprocess mock. Build ini
memakai wallet file tersinkron yang sudah ada di workdir spike dan
refresh berkala, bukan restore tiap kali.

### Angka chain dilabeli batas, bukan angka persis

Alasan lengkap di README ("Why chain figures are bounds"). Intinya:
scan dari restore timestamp 23 Apr 2025 + held dashboard mencakup
Freedom Swap. Semua angka chain dilabeli BATAS BAWAH (held ZANO, held
fUSD, coverage chain) atau BATAS ATAS (circulating chain) di output CLI,
report HTML, dan history. Ambang perbandingan (minted 0,1%, ZANO 1%,
coverage 0,02 absolut, held/circulating 5%) adalah band operator, bukan
fakta protokol, dan didokumentasikan sebagai band di README, report,
dan `compare.py`.

### Harga ZANO dashboard untuk coverage chain

Coverage chain memakai harga ZANO dashboard supaya kedua coverage
sebanding (harga sama, input reserve dan circulating berbeda). Harga
itu sendiri di-cross-check ke CoinGecko dan Freedom Swap; kegagalan
cross-check dilaporkan, bukan ditebak.

## 3. Pengujian

- `python3 -m unittest discover -s tests`: 34 test, semua lolos.
  Cakupan: parser dashboard terhadap salinan asli halaman 4 Des 2026
  (disalin dari fixture fusd-watch, asal dicatat di
  tests/fixtures/README.md); parser dump toleran (file lengkap, terpotong
  di tengah entri, terpotong di tengah string, tanpa marker penutup,
  jumlah fUSD persis 6.300.004,3286 dari fixture sintetis, filter key
  image spent); logika perbandingan COCOK/SELISIH termasuk nilai batas
  (tepat di ambang = COCOK, lewat ambang = SELISIH); matematika chain
  (circulating batas atas, coverage batas bawah); klien JSON-RPC dengan
  urlopen mock (bentuk respons get_asset_info dan getbalance asli dari
  PROBE-NOTES.md, fallback Explorer, gagal dua kaki); ekstraksi seed
  dari cuplikan HTML sintetis (seed inventi, bukan seed asli); render
  report dari baris sintetis; konstruksi perintah restore dan wallet RPC
  dengan subprocess mock; parser terhadap file dump asli spike
  (16 output, total persis, bila workdir spike ada).
- Instalasi terverifikasi: `python3 -m venv`, `pip install -e . --no-deps`,
  `fusd-reserve-verifier --version` (0.1.0) dan `verify`/`history`/
  `report` jalan dan memberi output yang sama dengan run
  `PYTHONPATH=src python3 -m fusd_reserve_verifier`.
- Ruff/pytest TIDAK tersedia di VM dan TIDAK diinstal (sesuai
  VALKYRA-NOTES); gaya kode dipatuhi manual, panjang baris maks 120,
  tanpa em dash di file mana pun (dicek dengan grep).
- Satu kegagalan saat build yang sudah diperbaiki: run live pertama
  gagal di kaki dump ("simplewallet wrote no dump_transfers.txt") karena
  file ditulis di sebelah binary, bukan di working directory. Perbaikan:
  tool mencari di kedua lokasi; ditambah test dengan fake binary yang
  menulis di sebelah dirinya. Run live kedua berhasil penuh (15,1 dtk).

## 4. Pemeriksaan kebocoran (grep, hanya jumlah)

- Seed asli: `grep -r -c -F -f <tracking-seed.txt>` di seluruh repo:
  **0 kecocokan di file mana pun.**
- Password wallet: `grep -r -c -F -f <wallet-password.txt>`:
  **0 kecocokan di file mana pun.**
- Prefix alamat tracking "aZxbBF": **3 kecocokan**, semuanya merujuk
  fixture sintetis yang sama (alamat inventi di
  tests/fixtures/verify-reserves-snippet.html, assertion
  `startswith` di test, dan penjelasan di bagian ini sendiri).
  Bukan seed asli; grep seed lengkap di atas tetap 0.
- Em dash (U+2014): **0 kecocokan** di file repo mana pun.
- Stdout mentah CLI wallet tidak disimpan ke repo (berisi alamat
  tracking). Wallet file (21 MB) tidak disalin ke repo.
- `data/history.jsonl` dan `data/report.html` berisi angka live run di
  atas; tidak ada seed/password di dalamnya (tercakup grep di atas).

## 5. Kekurangan yang diketahui

- Angka chain adalah batas bawah / batas atas (lihat bagian 2). SELISIH
  coverage saja bukan bukti dashboard salah; urai dulu seperti bagian 1.
- Scan awal dari timestamp seed ~33 menit sekali jalan (812.708 blok di
  spike). Refresh berikutnya murah (run ini: dump 4,6 dtk, total 15,1 dtk).
- `dump_transfers.txt` terpotong di akhir; parser tahan, tapi potongan
  di dalam entri terakhir akan menghilangkan entri itu tanpa jejak.
  Live run ini mengurai 960 entri sebelum potongan.
- Bila wallet RPC sudah berjalan saat `verify` dipanggil, kaki fUSD
  dilewati (wallet terkunci); jalankan `verify` saat RPC berhenti untuk
  mendapat kedua kaki. Catatan ini tercetak di output, bukan diam-diam.
- Explorer `get_asset_supply` rusak saat probing (5 Des 2026); bila
  daemon mati dan Explorer masih rusak, supply leg gagal total dan
  `verify` berhenti dengan jelas.
- Forwarder CONNECT hanya dibutuhkan di mesin tanpa egress TCP langsung
  (VM ini). Bila port 11050 tidak merespons, jalankan ulang
  `tools/connect-forwarder.py` (forwarder berjalan di 127.0.0.1:11050
  saat build ini). Di mesin dengan egress langsung, forwarder tidak
  diperlukan.
- Parser dashboard gagal dengan pesan jelas bila layout freedomdollar.com
  berubah, bukan angka basi.
- Riwayat saat ini 3 verifikasi (run build 09:27:52Z + recheck independen
  koordinator 09:30:56Z + recheck independen divisi konten creator
  09:32:49Z, lihat bagian 6 dan 7). Tren baru bermakna setelah cron
  berjalan beberapa hari.
- Restore dari seed TIDAK diuji ulang end-to-end di build ini; bukti
  restore adalah spike 5 Des 2026 (lihat bagian 2).

## 6. Recheck independen koordinator (5 Des 2026, 09:30:56 UTC)

Koordinator menjalankan ulang `verify` dari repo dengan flag yang sama
(forwarder 127.0.0.1:11050, wallet file tersinkron workdir spike).
Hasilnya mereproduksi run build: minted COCOK persis, held
6.300.004,3286 (16 output unspent, sama persis), reserve ZANO
1.577.497,94 (sama persis), circulating chain 5.699.995,6714.
Dashboard bergerak sedikit antar run (coverage recomputed 0,6791x dari
0,6797x; harga ZANO dashboard berubah), jadi coverage chain ikut
bergerak (0,6551x dari 0,6556x) dengan status yang sama: SELISIH,
CRITICAL di kedua sisi. Shortfall chain $1.966.058,05 (dari
$1.962.903,06). CoinGecko $2,37 (+0,13%); Freedom Swap $2,37,
1,002 / 0,998. Durasi 15,3 dtk. Record kedua tersimpan di
`data/history.jsonl`; report di-regenerate dari 2 record dan angkanya
cocok dengan output CLI. Tidak ada seed/password di record baru ini
(tercakup grep bagian 4).

## 7. Recheck independen divisi konten creator (5 Des 2026, 09:32:49 UTC)

Divisi konten creator menjalankan ulang `verify` dari repo dengan flag
yang sama, dan test suite (34/34 lolos). Record ketiga tersimpan: angka
chain sama persis dengan dua record sebelumnya (reserve ZANO
1.577.497,94; held fUSD 6.300.004,3286 dari 16 output unspent;
circulating chain 5.699.995,6714), coverage chain 0,6551x vs dashboard
0,6791x, status SELISIH, CRITICAL di kedua sisi. Shortfall chain
$1.966.058,05. Pemeriksaan kebocoran mereka: em dash asli 0
(satu-satunya hit grep adalah escape `\u2014` di dalam assertion test,
bukan karakter em dash). Temuan mereka dari recheck ini: data/report.html
masih digenerate dari 2 record dan tabel live status README masih memakai
angka record 1, sementara history sudah 3 record. Perbaikan sinkronisasi
(report di-regenerate dari 3 record, tabel README dan bagian 5 disamakan
dengan record terbaru) dilakukan setelah recheck ini, sebagai commit
lanjutan di atas commit v0.1.0.

const BACKUP_VERSION = 1;

const BACKUP_TABS = {
  rekap_laporan: "Rekap_Laporan",
  rekap_supervisi: "Rekap_Supervisi",
  jadwal_spg: "Jadwal_SPG",
  master_warkop: "Master_Warkop",
  nama_spg: "Master_Nama_SPG",
  nama_supervisi: "Master_Nama_Supervisi",
  nama_team: "Master_Nama_Team",
  team_brand: "Master_Team_Brand",
  brand_rokok: "Master_Brand_Rokok",
  target_brand: "Master_Target_Brand",
  harga_konsumen: "Master_Harga_Konsumen",
  fee_master: "Master_Fee_SPG_Supervisi",
  plat_kendaraan: "Master_Plat_Kendaraan",
  jadwal_detail: "Jadwal_SPG_Detail",
  akses_user: "Master_Akses_User",
  status_warkop: "Status_Warkop_Kunjungan",
  pengaturan_geotag: "Pengaturan_Geotag",
  stok_supervisi: "Stok_Supervisi",
  titik_lkk_aktif: "Titik_LKK_Aktif_Team",
  master_bumo: "Master_BUMO",
  geojson_index: "GeoJSON_Index",
};

const DATASET_KEYS = [
  "rekap_laporan",
  "rekap_supervisi",
  "jadwal_spg",
  "master_warkop",
];

const MASTER_KEYS = Object.keys(BACKUP_TABS).filter(
  (key) => !DATASET_KEYS.includes(key),
);
const OPTIONAL_MASTER_KEYS_ON_LOAD = ["fee_master"];

function doPost(e) {
  try {
    const request = JSON.parse(e.postData.contents);
    checkToken_(request.token);

    if (request.action === "backup") {
      return jsonResponse_(backup_(request));
    }
    if (request.action === "load") {
      return jsonResponse_(loadBackup_());
    }
    throw new Error("Action tidak dikenal.");
  } catch (error) {
    return jsonResponse_({
      status: "error",
      message: error && error.message ? error.message : "Permintaan gagal.",
    });
  }
}

function backup_(request) {
  if (request.backup_version !== BACKUP_VERSION) {
    throw new Error("Versi backup tidak didukung.");
  }
  if (
    !request.datasets ||
    typeof request.datasets !== "object" ||
    Array.isArray(request.datasets) ||
    !request.master_data ||
    typeof request.master_data !== "object" ||
    Array.isArray(request.master_data)
  ) {
    throw new Error("Snapshot datasets/master_data tidak lengkap.");
  }
  DATASET_KEYS.forEach((key) => {
    if (!(key in request.datasets) || !Array.isArray(request.datasets[key])) {
      throw new Error("Dataset tidak ditemukan atau formatnya salah: " + key);
    }
    if (request.datasets[key].some((row) => !Array.isArray(row))) {
      throw new Error("Format baris dataset tidak valid: " + key);
    }
  });
  MASTER_KEYS.forEach((key) => {
    if (!(key in request.master_data)) {
      throw new Error("Data master tidak ditemukan: " + key);
    }
  });

  const spreadsheet = getSpreadsheet_();
  const updatedSheets = [];

  DATASET_KEYS.forEach((key) => {
    writeRows_(getSheet_(spreadsheet, BACKUP_TABS[key]), request.datasets[key]);
    updatedSheets.push(BACKUP_TABS[key]);
  });

  MASTER_KEYS.forEach((key) => {
    const sheet = getSheet_(spreadsheet, BACKUP_TABS[key]);
    sheet.clearContents();
    sheet.getRange(1, 1).setValue(JSON.stringify(request.master_data[key]));
    updatedSheets.push(BACKUP_TABS[key]);
  });

  return {
    status: "success",
    backup_version: BACKUP_VERSION,
    updated_sheets: updatedSheets,
    message: "Backup selesai.",
  };
}

function loadBackup_() {
  const spreadsheet = getSpreadsheet_();
  const datasets = {};
  const masterData = {};
  const loadedSheets = [];

  DATASET_KEYS.forEach((key) => {
    const sheet = getSheet_(spreadsheet, BACKUP_TABS[key], false);
    if (!sheet) {
      throw new Error("Tab tidak ditemukan: " + BACKUP_TABS[key]);
    }
    const lastRow = sheet.getLastRow();
    const lastColumn = sheet.getLastColumn();
    datasets[key] =
      lastRow && lastColumn
        ? sheet.getRange(1, 1, lastRow, lastColumn).getDisplayValues()
        : [];
    loadedSheets.push(BACKUP_TABS[key]);
  });

  MASTER_KEYS.forEach((key) => {
    const sheet = getSheet_(spreadsheet, BACKUP_TABS[key], false);
    if (!sheet) {
      if (OPTIONAL_MASTER_KEYS_ON_LOAD.includes(key)) {
        return;
      }
      throw new Error("Tab tidak ditemukan: " + BACKUP_TABS[key]);
    }
    const rawValue = sheet.getRange(1, 1).getDisplayValue();
    if (rawValue === "" && OPTIONAL_MASTER_KEYS_ON_LOAD.includes(key)) {
      return;
    }
    try {
      masterData[key] = rawValue === "" ? null : JSON.parse(rawValue);
    } catch (error) {
      throw new Error("Data master pada tab tidak valid: " + BACKUP_TABS[key]);
    }
    loadedSheets.push(BACKUP_TABS[key]);
  });

  return {
    status: "success",
    backup_version: BACKUP_VERSION,
    loaded_sheets: loadedSheets,
    datasets: datasets,
    master_data: masterData,
    restored_at: new Date().toISOString(),
  };
}

function writeRows_(sheet, rows) {
  if (!Array.isArray(rows)) {
    throw new Error("Format dataset harus berupa array.");
  }
  sheet.clearContents();
  if (!rows.length) {
    return;
  }
  if (rows.some((row) => !Array.isArray(row))) {
    throw new Error("Setiap baris dataset harus berupa array.");
  }

  const width = Math.max(...rows.map((row) => row.length));
  if (!width) {
    return;
  }
  const values = rows.map((row) =>
    Array.from({ length: width }, (_, index) =>
      normalizeCell_(row[index]),
    ),
  );
  sheet.getRange(1, 1, values.length, width).setValues(values);
}

function normalizeCell_(value) {
  if (value === null || value === undefined) {
    return "";
  }
  if (typeof value === "string" && /^[=+\-@]/.test(value)) {
    return "'" + value;
  }
  return value;
}

function getSpreadsheet_() {
  const properties = PropertiesService.getScriptProperties();
  const spreadsheetId = properties.getProperty("SPREADSHEET_ID");
  const spreadsheet = spreadsheetId
    ? SpreadsheetApp.openById(spreadsheetId)
    : SpreadsheetApp.getActiveSpreadsheet();
  if (!spreadsheet) {
    throw new Error(
      "Atur Script Property SPREADSHEET_ID untuk project Apps Script standalone.",
    );
  }
  return spreadsheet;
}

function getSheet_(spreadsheet, name, createIfMissing) {
  const create = createIfMissing !== false;
  let sheet = spreadsheet.getSheetByName(name);
  if (!sheet && create) {
    sheet = spreadsheet.insertSheet(name);
  }
  return sheet;
}

function checkToken_(receivedToken) {
  const expectedToken = PropertiesService.getScriptProperties().getProperty(
    "GOOGLE_SHEET_TOKEN",
  );
  if (!expectedToken || receivedToken !== expectedToken) {
    throw new Error("Token Google Sheet tidak valid atau belum dikonfigurasi.");
  }
}

function jsonResponse_(value) {
  return ContentService.createTextOutput(JSON.stringify(value)).setMimeType(
    ContentService.MimeType.JSON,
  );
}

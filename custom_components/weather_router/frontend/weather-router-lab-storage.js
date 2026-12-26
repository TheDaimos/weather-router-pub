// Internal admin surface, populated entirely from registered backend products
// and provider descriptions (storage_info.py). No static provider list here.
const Lab = customElements.get("weather-router-lab");
if (!Lab) throw new Error("Lab muss vor Speicherverwaltung geladen sein");
const p = Lab.prototype;
if (!p.__wrStorage) {
  p.__wrStorage = true;
  const previous = p._renderShell;
  const el = (tag, text, attrs={}) => {
    const n=document.createElement(tag); if(text!=null)n.textContent=text;
    for(const [k,v] of Object.entries(attrs))if(v!=null)n.setAttribute(k,v);
    return n;
  };
  const mib = value => {
    if(value==null)return "unbekannt";
    const miB=Number(value)/1048576;
    if(miB>0&&miB<0.01)return "< 0,01 MiB";
    return `${miB.toLocaleString("de-DE",{maximumFractionDigits:2})} MiB`;
  };
  const time = value => value ? new Date(value*1000).toLocaleString("de-DE") : "Keine Erfassung";
  const stateText = code => ({status_error:"Status nicht lesbar",ready:"Bereit",degraded:"Eingeschränkt",error:"Fehler",stale:"Veraltet",empty:"Noch keine Daten",disabled:"Deaktiviert",
    not_checked:"Noch nicht geprüft",pending_migration:"Altbestand – Übernahme ausstehend",not_available:"Noch nicht verfügbar",source_error:"Quellenfehler",
    temporarily_unavailable:"Vorübergehend nicht erreichbar",loading:"Wird geprüft",not_applicable:"Interne Daten – keine eigene Quelle"})[code]||"Unbekannt";
  const sourceText = code => ({ready:"Erreichbar",stale:"Erreichbar, keine neuen Daten"})[code]||stateText(code);
  const poolReasonText = code => ({
    history_incomplete:"Historie noch unvollständig",
    unrecognized_temporary_files:"Unbekannte temporäre Dateien vorhanden",
    recovery_invalid_record:"Ungültiger Datensatz bei der Wiederherstellung",
    integrity_recovery_required:"Wiederherstellung nach Integritätsfehler erforderlich",
    settings_write_failed:"Speichereinstellungen konnten nicht geschrieben werden",
    pending_resize:"Größenänderung steht aus",
    product_status_error:"Status mindestens eines Speicherprodukts nicht lesbar",
  })[code]||`Weitere Einschränkung (${code})`;
  const controlTitle = {retention:"Aufbewahrung",priority:"Historienpriorität",clear:"Leeren",reload:"Neu laden"};
  const errorText = code => ({capacity_exhausted:"Der Pool ist voll; geschützte Daten bleiben erhalten.",
    disk_space_exhausted:"Auf dem Datenträger fehlt freier Platz.",busy:"Dateien werden gerade verwendet. Bitte erneut versuchen.",
    reload_not_authorized:"Nachladen ist für diese Quelle derzeit nicht freigegeben.",
    source_cooldown:"Die letzte Wartungsaktion liegt erst wenige Sekunden zurück.",
    control_not_supported:"Diese Aktion wird für dieses Speicherprodukt nicht angeboten.",
    confirmation_required:"Die Aktion muss ausdrücklich bestätigt werden."})[code]||"Der Vorgang konnte nicht abgeschlossen werden.";
  // Status-level failures: stable backend codes only, never paths or exception text.
  const loadErrorText = code => ({storage_initializing:"Speicherpool wird initialisiert. Bitte in wenigen Sekunden erneut versuchen.",
    storage_pool_unavailable:"Speicherpool nicht verfügbar. OPERA arbeitet weiter mit dem bisherigen eigenen Speicher; Details im Home-Assistant-Protokoll.",
    storage_unavailable:"Speicherpool nicht verfügbar.",
    storage_migration_failed:"Übernahme der Altbestände nach /config/.cache/weather_router ist fehlgeschlagen. Alle Daten bleiben unverändert erhalten; Details im Home-Assistant-Protokoll.",
    storage_rollback_prepared:"Rückfall vorbereitet: Die Wetterdaten liegen wieder an den Pfaden von 1.0.5.2. Jetzt 1.0.5.2 per DRA installieren und neu starten. Ohne Rückfall übernimmt der nächste Start die Daten erneut nach /config/.cache.",
    storage_status_read_failed:"Fehler beim Lesen des Speicherstatus. Details stehen im Home-Assistant-Protokoll.",
    pending_migration_headroom:"Altbestandsmigration ausstehend: Es fehlt Platz im Pool.",
    storage_disk_unavailable:"Datenträger nicht verfügbar oder voll.",storage_permission_denied:"Unzureichende Berechtigung für das Speicherverzeichnis.",
    storage_io_error:"Ein-/Ausgabefehler beim Speicherzugriff.",unauthorized:"Unzureichende Berechtigung: nur für Administratoren.",
    unknown_error:"Unerwarteter Fehler im Backend. Details stehen im Home-Assistant-Protokoll."})[code]||"Speicherstatus nicht verfügbar.";
  const diagnosis = (code,lab) => JSON.stringify({schema:"weather_router.storage_ui_error.v1",code:/^[a-z_]{1,80}$/.test(code||"")?code:"connection_error",
    build:lab?.constructor?.buildVersion||null,channel:lab?.constructor?.buildChannel||null,at:new Date().toISOString()},null,2);
  const backupText = s => ({excluded:"Vom Home-Assistant-Backup ausgeschlossen",partially_included:"Teilweise im Backup: Altbestände liegen noch im backuprelevanten Pfad",
    included:"ACHTUNG: wird von diesem Backup-System mitgesichert",unverified:"Ausschluss für diese Supervisor-Version nicht bestätigt",unknown:"Backup-Status unbekannt"})[s]||"Backup-Status unbekannt";
  const basisText = b => ({supervisor_rule_cache:`Supervisor-Regel „.cache/*“${b?.supervisor?" (Supervisor "+b.supervisor+")":""}`,core_rule_cache:"Core-Regel „.cache/*“",
    supervisor_release_unverified:"Regel seit Feb. 2026, Release nicht verifiziert",supervisor_without_cache_rule:"Supervisor ohne .cache-Regel",
    core_backup_without_cache_rule:"Core-Backup ohne .cache-Regel",supervisor_version_unknown:"Supervisor-Version unbekannt"})[b?.basis]||"";
  const originText = o => ({existing:"Bestehender Pool",migrated:"Bestände aus .storage übernommen",initialized_new:"Neu angelegt",
    initialized_after_restore:"Nach Wiederherstellung neu initialisiert – Wetterdaten sind bewusst nicht im Backup enthalten",
    existing_after_restore:"Bestehender Pool nach Wiederherstellung der Konfiguration",rollback_prepared:"Rückfall vorbereitet"})[o]||"Unbekannt";
  const itemText = r => ({migrated:"übernommen und geprüft",moved_previously:"bereits übernommen",no_legacy:"kein Altbestand",
    merged_legacy:"wiederhergestellten Altbestand zusammengeführt",merged_with_conflicts:"zusammengeführt, abweichende Dateien zur Prüfung beiseitegelegt",
    returned:"für Rückfall zurückverschoben",error:"Fehler"})[r?.status]||"unbekannt";
  const itemName = {pool:"Speicherpool",opera_ring:"OPERA-Altbestand",dwd_validity:"DWD-Gültigkeitsmasken"};
  const implText = s => ({implemented:"Implementiert",partial:"Teilweise implementiert – einzelne Produkte noch nicht verfügbar",prepared:"Vorbereitet – Quellenanbindung noch nicht implementiert"})[s]||"Unbekannt";
  const historyText = r => r.history_kind==="replaced_journal"?"Aktueller Journalstand (wird fortlaufend ersetzt)":
    r.history_kind==="working_copies"?"Interne Arbeitskopien, automatisch verwaltet":
    r.history_incomplete?"Historie unvollständig; Zeitspanne ist keine lückenlose Beobachtung.":"Historie lückenlos im erwarteten Takt";

  // ---- open/closed state: reset on every new call, kept during operation ----
  p._wrStorageUi=function(){return this.__wrStorageUiState||=( {providers:new Set(),products:new Set()} );};

  p._renderShell = function(...args) {
    const result=previous.apply(this,args);
    const root=this.shadowRoot, sidebar=root?.querySelector(".sidebar");
    if(sidebar&&!root.getElementById("wr-storage-open")){
      const button=el("button","Speicherverwaltung",{id:"wr-storage-open",type:"button","aria-haspopup":"dialog"});
      button.style.cssText="padding:14px;border:1px solid #6b90b2;border-radius:12px;background:#142b40;color:#eff8ff;font:600 15px system-ui;cursor:pointer;width:100%;margin-bottom:12px";
      button.onclick=()=>this._wrStorageOpen(); sidebar.prepend(button);
    }
    return result;
  };
  p._wrStorageOpen = async function(){
    const root=this.shadowRoot;
    let dialog=root.getElementById("wr-storage-dialog");
    if(!dialog){
      const style=el("style",`.wr-storage{box-sizing:border-box;width:min(960px,96vw);max-height:92dvh;border:1px solid #4d7193;border-radius:18px;padding:0;color:#e8f1fa;background:#0f1b2b;font:14px system-ui;overflow:auto}.wr-storage::backdrop{background:#0009}.wr-storage header{position:sticky;top:0;background:#14263c;z-index:2;display:flex;align-items:center;justify-content:space-between;padding:14px;gap:12px}.wr-storage main{padding:18px}.wr-storage h2{margin:0;font-size:19px}.wr-storage h3{margin:24px 0 12px}.wr-storage button,.wr-storage select{font:inherit;border:1px solid #527598;border-radius:8px;padding:10px;background:#1a324e;color:inherit;min-height:44px;cursor:pointer}.wr-storage button:disabled{opacity:.45;cursor:default}.wr-storage .wr-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}.wr-storage .wr-metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}.wr-storage .wr-metric{background:#1b2e45;border-radius:10px;padding:12px}.wr-storage .wr-chart{height:24px;display:flex;border-radius:8px;overflow:hidden;background:#293b51;margin:12px 0}.wr-storage .wr-note{color:#c1d2e6;font-size:13px;overflow-wrap:anywhere}.wr-storage label{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-top:10px}.wr-storage input[type=range]{width:100%;min-height:44px}.wr-storage .wr-status{white-space:pre-wrap;overflow-wrap:anywhere;padding:10px;background:#192a40;border-radius:8px;min-height:22px}
.wr-storage .wr-acc{border:1px solid #344d68;border-radius:10px;margin:8px 0;background:#132338}.wr-storage .wr-acc .wr-acc{margin:6px 0;background:#172a41}
.wr-storage .wr-acc-row{display:flex;align-items:center;gap:8px;padding:2px 6px 2px 2px}
.wr-storage .wr-acc-toggle{flex:1;min-width:0;display:flex;align-items:center;gap:10px;border:0;background:transparent;text-align:left;padding:10px 8px;border-radius:8px}
.wr-storage .wr-acc-toggle:focus-visible,.wr-storage .weather-provider-info:focus-visible{outline:2px solid #efc879;outline-offset:2px}
.wr-storage .wr-chev{display:inline-block;width:14px;line-height:1;text-align:center;transform-origin:50% 50%;transition:transform .12s ease;opacity:.75;flex:none}.wr-storage .wr-acc-toggle[aria-expanded=true] .wr-chev{transform:rotate(90deg)}
.wr-storage .wr-acc-name{flex:1;min-width:0;font-weight:650;overflow-wrap:anywhere}.wr-storage .wr-acc-bytes{flex:none;font-variant-numeric:tabular-nums;text-align:right;min-width:86px;opacity:.9}
.wr-storage .wr-acc-state{flex:none;font-size:11px;padding:2px 6px;border-radius:999px;background:#2a3d55}.wr-storage .wr-acc-state[data-tone=warn]{background:#5a4320}.wr-storage .wr-acc-state[data-tone=off]{opacity:.65}
.wr-storage .wr-acc-panel{padding:0 10px 10px 30px}.wr-storage .wr-acc .wr-acc .wr-acc-panel{padding:0 12px 12px 30px}
.wr-storage .wr-acc-row .weather-provider-info{flex:none;width:36px;min-width:36px;height:36px;min-height:36px;padding:0;border-radius:50%;font-size:15px;line-height:1;display:inline-flex;align-items:center;justify-content:center}
.wr-storage .wr-storage-info{position:fixed;z-index:20;inset:6vh auto auto 50%;transform:translateX(-50%);width:min(620px,calc(100vw - 28px));max-height:84dvh;display:flex;flex-direction:column;overflow:hidden;box-sizing:border-box;background:#101d2e;color:#e8f1fa;border:1px solid color-mix(in srgb,#d4af37 55%,#4d7193);border-radius:14px;box-shadow:0 18px 48px #000a}.wr-storage .wr-storage-info .provider-info-head{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 14px;border-bottom:1px solid #344d68;background:#16283e}.wr-storage .wr-storage-info .provider-info-head strong{font-size:16px}.wr-storage .wr-storage-info .gold{color:#d4af37}.wr-storage .wr-storage-info .provider-info-close{width:44px;min-width:44px;height:44px;min-height:44px;padding:0;font-size:22px;border-radius:10px;line-height:1}.wr-storage .wr-storage-info .provider-info-body{overflow:auto;padding:12px 14px;font-size:13px;line-height:1.45}.wr-storage .wr-storage-info .provider-info-block{border:1px solid #344d68;border-radius:10px;padding:10px;background:#152539}.wr-storage .wr-storage-info .provider-info-block h3{margin:0 0 6px;font-size:12px;color:#d4af37}.wr-storage .wr-storage-info .provider-info-block ul{margin:4px 0 0;padding-left:18px}.wr-storage .wr-storage-info .provider-info-link{color:#d4af37;overflow-wrap:anywhere}
.wr-storage .wr-limit-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.wr-storage .wr-limit-actions label{margin:0;gap:6px;flex-wrap:nowrap}
.wr-storage .wr-limit-input{box-sizing:border-box;width:6em;min-height:44px;background:#1a324e;color:inherit;border:1px solid #527598;border-radius:8px;padding:8px;font:inherit}
.wr-storage .wr-limit-input[aria-invalid=true]{border-color:#ff9b94}
.wr-storage .wr-limit-feedback{min-height:1.4em;margin:8px 0;color:#c1d2e6}
.wr-storage .wr-limit-feedback[data-tone=error]{color:#ffb4ae}
.wr-storage .wr-limit-feedback[data-tone=success]{color:#9edcb4}
@media(max-width:400px){.wr-storage .wr-limit-input{width:4.75em;padding-inline:5px}.wr-storage .wr-limit-actions button{font-size:13px;padding-inline:8px}}
.wr-storage .wr-storage-info[hidden]{display:none!important}
@media(max-width:600px){.wr-storage{width:98vw;max-height:96dvh}.wr-storage main{padding:12px}.wr-storage .wr-actions button{flex:1 1 130px}.wr-storage label select{width:100%}.wr-storage .wr-acc-panel,.wr-storage .wr-acc .wr-acc .wr-acc-panel{padding-left:12px}.wr-storage .wr-acc-bytes{min-width:70px;font-size:13px}.wr-storage .wr-acc-state{display:none}.wr-storage .wr-storage-info{inset:8px;transform:none;width:auto;max-height:none}}`);
      root.append(style);
      dialog=el("dialog",null,{id:"wr-storage-dialog",class:"wr-storage","aria-labelledby":"wr-storage-title"});
      const header=el("header");header.append(el("h2","Speicherverwaltung",{id:"wr-storage-title"}));
      const back=el("button","Zurück / Schließen",{type:"button"});back.onclick=()=>dialog.close();header.append(back);
      const info=el("section",null,{id:"wr-storage-info",class:"provider-info-window wr-storage-info",hidden:"",role:"dialog","aria-modal":"false","aria-labelledby":"wr-storage-info-title"});
      const ihead=el("div",null,{class:"provider-info-head"});
      const ititle=el("strong");ititle.append(el("span","ⓘ ",{class:"gold"}),el("span","Information",{id:"wr-storage-info-title"}));
      const iclose=el("button","×",{id:"wr-storage-info-close",class:"provider-info-close",type:"button",title:"Schließen","aria-label":"Information schließen"});
      iclose.onclick=()=>this._wrStorageInfoClose();
      ihead.append(el("div").appendChild(ititle).parentNode,iclose);
      info.append(ihead,el("div",null,{id:"wr-storage-info-body",class:"provider-info-body"}));
      dialog.append(header,el("main",null,{id:"wr-storage-body"}),info);root.append(dialog);
      // Escape closes an open info window first, never the whole administration.
      dialog.addEventListener("cancel",e=>{if(!info.hidden){e.preventDefault();this._wrStorageInfoClose();}});
      dialog.addEventListener("close",()=>{const card=root.getElementById("wr-git-export-receipt");if(card&&card.parentNode===dialog)root.append(card);});
    }
    if(!dialog.open){this.__wrStorageUiState={providers:new Set(),products:new Set()};this._wrStorageInfoClose();dialog.showModal();}
    await this._wrStorageLoad();
  };

  // ---- info window (inside the modal; never a nested dialog chain) ----
  p._wrStorageInfoClose=function(){
    const info=this.shadowRoot?.getElementById("wr-storage-info");if(!info||info.hidden)return;
    info.hidden=true;const back=this.__wrStorageInfoReturn;this.__wrStorageInfoReturn=null;
    if(back&&back.isConnected)back.focus();
  };
  p._wrStorageInfoShow=function(title,blocks,trigger){
    const root=this.shadowRoot,info=root.getElementById("wr-storage-info"),body=root.getElementById("wr-storage-info-body");
    root.getElementById("wr-storage-info-title").textContent=title;body.replaceChildren();
    for(const [heading,value,link]of blocks){if(value==null||value==="")continue;
      const block=el("div",null,{class:"provider-info-block"});block.style.marginBottom="8px";block.append(el("h3",heading));
      if(Array.isArray(value)){const ul=el("ul");value.forEach(v=>ul.append(el("li",v)));block.append(ul);}
      else if(link){const a=el("a",value,{href:value,target:"_blank",rel:"noopener noreferrer",class:"provider-info-link"});block.append(a);}
      else block.append(el("div",value));
      body.append(block);}
    this.__wrStorageInfoReturn=trigger||null;info.hidden=false;root.getElementById("wr-storage-info-close").focus();
  };
  p._wrStorageProviderInfo=function(provider,trigger){
    const rows=(this._wrStorageStatus?.products||[]).filter(r=>provider.products.includes(r.id));
    this._wrStorageInfoShow(provider.name,[
      ["Aufgabe",provider.task||"Für diesen Provider ist noch keine Beschreibung hinterlegt."],
      ["Herkunft der Daten",provider.origin],
      ["Enthaltene Speicherprodukte",rows.map(r=>`${r.label}${r.available?"":" (noch nicht verfügbar)"}`)],
      ["Implementierungsstatus",implText(provider.implementation)],
      ["Offizielle Informationsquelle",provider.source_url,true]],trigger);
  };
  p._wrStorageProductInfo=function(row,trigger){
    const i=row.info||{};
    this._wrStorageInfoShow(row.label,[
      ["Bedeutung",i.meaning||"Keine Beschreibung hinterlegt."],["Art der Daten",i.kind],["Gespeichert wird",i.stores],
      ["Warum gespeichert",i.why],["Aufbewahrung und Löschung",i.retention_note],
      ["Verfügbare Einstellungen",(row.controls||[]).length?(row.controls||[]).map(c=>controlTitle[c]||c):"Keine – automatisch verwaltet"]],trigger);
  };

  p._wrStorageLoad=async function(){
    const root=this.shadowRoot,body=root.getElementById("wr-storage-body"),dialog=root.getElementById("wr-storage-dialog");
    const scroll=dialog?.scrollTop||0,first=!this._wrStorageStatus||!body.childElementCount;
    if(first)body.replaceChildren(el("p","Speicherstatus wird geprüft …",{role:"status"}));
    try {const s=await this._hass.callWS({type:"weather_router/storage",action:"status"});this._wrStorageStatus=s;this._wrStorageRender(s);
      if(dialog)dialog.scrollTop=scroll;}
    catch(e){
      const code=e?.code||"connection_error";this._wrStorageStatus=null;
      const retry=el("button","Erneut versuchen",{type:"button"});retry.onclick=()=>this._wrStorageLoad();
      const copy=el("button","Diagnose kopieren",{type:"button"});const note=el("p","",{class:"wr-note",role:"status","aria-live":"polite"});
      const text=diagnosis(code,this);
      copy.onclick=async()=>{try{await navigator.clipboard.writeText(text);note.textContent="Bereinigte Diagnose kopiert.";}catch(_){note.textContent=text;}};
      const actions=el("div",null,{class:"wr-actions"});actions.append(retry,copy);
      body.replaceChildren(el("p",loadErrorText(code),{role:"alert"}),el("p",`Fehlercode: ${code}`,{class:"wr-note"}),actions,note);
    }
  };
  p._wrStorageCall=async function(message){
    const setting=message.action==="configure"&&message.max_mib!=null;
    const statusId=setting?"wr-storage-limit-feedback":"wr-storage-action-status";
    const status=this.shadowRoot.getElementById(statusId);
    if(status){status.textContent="Vorgang läuft …";delete status.dataset.tone;}
    const buttons=[...this.shadowRoot.querySelectorAll("#wr-storage-body button, #wr-storage-body select, #wr-storage-limit, #wr-storage-limit-input")].map(node=>({node,disabled:node.disabled}));
    buttons.forEach(({node})=>node.disabled=true);
    let text=null,alert=false;
    try {
      const result=await this._hass.callWS({type:"weather_router/storage",...message});
      const refresh=result.refresh;
      text=setting?"Einstellung gespeichert.":message.action==="configure"?"Einstellungen gespeichert.":message.action==="prepare_rollback"?"Rückfall vorbereitet.":
        `Vorher: ${mib(result.before_bytes)} · Nachher: ${mib(result.after_bytes)}\n`+
        (refresh?`Quellenprüfung: ${refresh.status||refresh.last_listing_outcome||"abgeschlossen"}${refresh.reason?" · "+refresh.reason:""}`:"Leeren abgeschlossen. Historie kann durch Neuladen nicht rückwirkend ersetzt werden.");
      alert=refresh?.status==="source_error";
    }catch(e){text=`${errorText(e?.code)} (${e?.code||"Verbindungsfehler"})`;alert=true;}
    try {await this._wrStorageLoad();} // keeps open/closed state and scroll position
    finally{buttons.filter(({node})=>node.isConnected).forEach(({node,disabled})=>node.disabled=disabled);}
    const node=this.shadowRoot.getElementById(statusId);
    if(node&&text){node.textContent=text;node.setAttribute("role",alert?"alert":"status");
      if(setting)node.dataset.tone=alert?"error":"success";}
  };
  p._wrStorageLocation=function(body,loc){
    if(!loc)return;
    body.append(el("h3","Speicherort & Backup"));
    const box=el("div",null,{class:"wr-metric"});
    const eff=loc.backup_effective||loc.backup?.status;
    box.append(el("div",`Speicherort: ${loc.data_root||"unbekannt"}`),
      el("strong",backupText(eff),{role:eff==="excluded"?"status":"alert"}),
      el("div",basisText(loc.backup),{class:"wr-note"}),
      el("div",`Herkunft: ${originText(loc.origin)}`,{class:"wr-note"}));
    for(const [name,row]of Object.entries(loc.migration||{}))box.append(el("div",`${itemName[name]||name}: ${itemText(row)}${row.reason?" ("+row.reason+")":""}${row.files?` · ${row.files} Dateien, ${mib(row.bytes)}`:""}`,{class:"wr-note",role:row.status==="error"?"alert":null}));
    if(loc.legacy_residue_bytes>0)box.append(el("p",`Im backuprelevanten Altpfad liegen noch ${mib(loc.legacy_residue_bytes)}.`,{role:"alert"}));
    if(loc.review_pending)box.append(el("p","Abweichende Dateien aus einem wiederhergestellten Altbestand liegen zur Prüfung unter /config/.cache/weather_router/restored-legacy (nicht im Backup).",{role:"note"}));
    box.append(el("p","Neustartpersistenz: Die Wetterdaten bleiben bei HA-Neustart, VM-Neustart und DRA-Update erhalten. Konfiguration, Speicherlimit, Aufbewahrung und Prioritäten sind Teil des HA-Backups; nach einer Wiederherstellung wird der Pool leer und kontrolliert neu aufgebaut.",{class:"wr-note"}),
      el("p","Hinweis: Dies betrifft reguläre Home-Assistant-Backups. Proxmox-Komplettsicherungen der VM (vzdump/Snapshot) sichern die ganze Festplatte und enthalten /config/.cache weiterhin.",{class:"wr-note"}));
    body.append(box);
  };

  // ---- two-level accordion -------------------------------------------------
  const accordion=(lab,{kind,id,title,bytes,state,tone,onInfo,infoLabel,build})=>{
    const ui=lab._wrStorageUi(),set=kind==="provider"?ui.providers:ui.products;
    const wrap=el("div",null,{class:"wr-acc","data-acc":kind,"data-id":id});
    const row=el("div",null,{class:"wr-acc-row"});
    const open=set.has(id),panelId=`wr-acc-${kind}-${id.replace(/[^a-z0-9_-]/gi,"_")}`;
    const toggle=el("button",null,{type:"button",class:"wr-acc-toggle","aria-expanded":String(open),"aria-controls":panelId});
    toggle.append(el("span","▸",{class:"wr-chev","aria-hidden":"true"}),el("span",title,{class:"wr-acc-name"}));
    if(state)toggle.append(el("span",state,{class:"wr-acc-state","data-tone":tone||null}));
    toggle.append(el("span",bytes,{class:"wr-acc-bytes"}));
    const info=el("button","i",{type:"button",class:"weather-provider-info","aria-label":infoLabel,title:infoLabel});
    // Info opens only the info window; it never toggles the accordion.
    info.addEventListener("click",e=>{e.preventDefault();e.stopPropagation();onInfo(info);});
    row.append(toggle,info);
    const panel=el("div",null,{class:"wr-acc-panel",id:panelId});panel.hidden=!open;
    let built=false;const ensure=()=>{if(!built){built=true;build(panel);}};
    if(open)ensure();
    toggle.addEventListener("click",()=>{const now=!set.has(id);if(now)set.add(id);else set.delete(id);
      toggle.setAttribute("aria-expanded",String(now));if(now)ensure();panel.hidden=!now;});
    wrap.append(row,panel);return wrap;
  };
  p._wrStorageProduct=function(panel,row){
    const c=row.controls||[];
    if(row.status_error){panel.append(el("p","Einzelne Datenquelle fehlerhaft: Status dieses Produkts konnte nicht gelesen werden. Andere Produkte sind nicht betroffen; Details im Home-Assistant-Protokoll.",{role:"alert"}));return;}
    if(!row.available){panel.append(el("p","Noch nicht verfügbar: Für dieses Produkt ist keine Quellenanbindung implementiert. Es werden keine Daten gespeichert.",{class:"wr-note"}));return;}
    panel.append(el("p",`Datenbestand: ${stateText(row.health)}${row.source_kind==="derived"?"":` · Quelle: ${sourceText(row.source_health?.status)}${row.source_health?.reason&&row.source_health.reason!=="none"?" ("+row.source_health.reason+")":""}`}`,{class:"wr-note"}),
      el("p",`${mib(row.actual_bytes)} · ${row.generation_count} ${row.history_kind==="replaced_journal"?"Journalstand":"Generationen"} · ${row.protected_count} geschützt${row.pending_legacy_bytes?" · Altbestand: "+mib(row.pending_legacy_bytes):""}`));
    if(row.generation_count)panel.append(el("p",`${row.time_axis_label||"Erfassungszeit"}: ${time(row.oldest_at)} bis ${time(row.newest_at)}.`,{class:"wr-note"}));
    if(row.source_kind!=="derived")panel.append(el("p",`Letzte Quellenprüfung: ${time(row.source_checked_at)} · letzter erfolgreicher Abruf: ${time(row.source_success_at)} · letzter neuer Datensatz: ${time(row.newest_at)}.`,{class:"wr-note"}));
    panel.append(el("p",historyText(row),{class:"wr-note",role:row.history_incomplete?"note":null}));
    if(c.includes("retention")){const retention=el("select",null,{"aria-label":`${row.label}: Aufbewahrung`});for(const h of row.retention_allowed_hours||[]){const o=el("option",`${h} Stunden`,{value:String(h)});o.selected=h===row.retention_hours;retention.append(o);}
      retention.onchange=()=>this._wrStorageCall({action:"configure",product:row.id,retention_hours:Number(retention.value)});
      const l=el("label","Aufbewahrung");l.append(retention);panel.append(l);
      if(row.recommended_min_bytes)panel.append(el("p",`Empfohlener Spielraum: ${mib(row.recommended_min_bytes)}`,{class:"wr-note"}));}
    if(c.includes("priority")){const weight=el("select",null,{"aria-label":`${row.label}: Historienpriorität`});for(const [v,t]of [["auto","Automatisch (empfohlen)"],["1","Niedrig"],["2","Normal"],["4","Hoch"],["8","Sehr hoch"]]){const o=el("option",t,{value:v});o.selected=(row.priority_mode==="auto"?"auto":String(row.weight))===v;weight.append(o);}
      weight.onchange=()=>this._wrStorageCall({action:"configure",product:row.id,priority_mode:weight.value==="auto"?"auto":"manual",...(weight.value==="auto"?{}:{weight:Number(weight.value)})});
      const l=el("label","Priorität zusätzlicher Historie (keine feste Partition)");l.append(weight);panel.append(l);}
    const acts=[["clear","Leeren"],["reload","Neu laden"],["clear_and_reload","Leeren & neu laden"]].filter(([a])=>a==="clear_and_reload"?c.includes("clear")&&c.includes("reload"):c.includes(a));
    if(acts.length){const actions=el("div",null,{class:"wr-actions"});
      for(const [action,title]of acts){const b=el("button",title,{type:"button"});b.disabled=(action!=="clear"&&(row.enabled===false||row.refresh_allowed===false));
        b.onclick=()=>{if(action!=="reload"&&!window.confirm(`${row.label}: gespeicherte Daten wirklich löschen? Andere Produkte bleiben erhalten.`))return;void this._wrStorageCall({action,product:row.id,confirm:action!=="reload"});};actions.append(b);}
      panel.append(actions);}
    else panel.append(el("p","Automatisch verwaltet – keine Benutzereinstellungen.",{class:"wr-note"}));
  };
  p._wrStorageRender=function(s){
    const body=this.shadowRoot.getElementById("wr-storage-body");body.replaceChildren();
    this._wrStorageLocation(body,s.location);
    body.append(el("h3","Übersicht"));
    const metrics=el("div",null,{class:"wr-metrics"});
    for(const [label,value]of [["Belegt",s.used_bytes],["Zusätzlich reserviert",s.reserved_inflight_bytes],["Im Pool frei",s.available_to_max_bytes],["Physisch frei",s.filesystem_free_bytes],["Empfohlener Bedarf",s.recommended_min_bytes]]){
      const m=el("div",null,{class:"wr-metric"});m.append(el("div",label),el("strong",mib(value)));metrics.append(m);
    }body.append(metrics);
    if(s.minimum_shortfall_bytes>0)body.append(el("p",`Unter empfohlenem Speicherbedarf: ${mib(s.minimum_shortfall_bytes)} fehlen. Das gewählte Limit bleibt gültig; Historie kann kürzer ausfallen.`,{role:"note"}));
    if(s.health){
      const reasons=s.reasons||[];
      const historyOnly=s.health==="degraded"&&reasons.length===1&&reasons[0]==="history_incomplete";
      const summary=historyOnly?poolReasonText(reasons[0]):[stateText(s.health),...reasons.map(poolReasonText)].join(" · ");
      body.append(el("p",`Speicherzustand: ${summary}`,{role:"status"}));
    }
    const providers=s.providers||[];const products=new Map((s.products||[]).map(r=>[r.id,r]));
    const chart=el("div",null,{class:"wr-chart",role:"img","aria-label":`Speicherbelegung ${mib(s.used_bytes)} von ${mib(s.max_bytes)}`});
    const legend=el("p",null,{class:"wr-note"});let i=0;
    for(const pr of providers){const span=el("span",null,{title:`${pr.name}: ${mib(pr.actual_bytes)}`});span.style.cssText=`width:${100*pr.actual_bytes/s.max_bytes}%;background:hsl(${(i++*83+190)%360} 55% 52%)`;chart.append(span);legend.append(el("span",`${String(pr.id).toUpperCase()}: ${mib(pr.actual_bytes)} · `));}
    for(const [name,value,color]of [["Metadaten",s.metadata_and_unindexed_bytes,"#7b869a"],["In Bearbeitung",s.inflight_total_bytes??s.reserved_inflight_bytes,"#d39b3d"],["Frei",s.available_to_max_bytes,"#293b51"]]){const span=el("span",null,{title:`${name}: ${mib(value)}`});span.style.cssText=`width:${100*value/s.max_bytes}%;background:${color}`;chart.append(span);legend.append(el("span",`${name}: ${mib(value)} · `));}
    body.append(chart,legend,el("p","Gelb zeigt temporäre Dateien und reservierten Platz für laufende Übertragungen. Nach Abschluss zählt die tatsächliche Dateigröße. Der Pool umfasst registrierte Quelldaten, nicht die Home-Assistant-Konfiguration.",{class:"wr-note"}));
    const bounds={min:"256",max:"2048",step:"1",value:String(s.max_bytes/1048576)};
    const limit=el("input",null,{...bounds,type:"range",id:"wr-storage-limit"});
    const input=el("input",null,{...bounds,type:"number",inputmode:"numeric",required:"",
      id:"wr-storage-limit-input",class:"wr-limit-input","aria-label":"Maximale Speicherpoolgröße in MiB",
      "aria-describedby":"wr-storage-limit-feedback"});
    const heading=el("label","Maximale Speicherpoolgröße (256–2.048 MiB)",{for:limit.id});
    const controls=el("div",null,{class:"wr-limit-actions"});
    const unit=el("label",null,{for:input.id});unit.append(input,el("span","MiB"));
    const save=el("button","Einstellung speichern",{type:"button"});
    const feedback=el("p","",{id:"wr-storage-limit-feedback",class:"wr-limit-feedback",role:"status"});
    const valid=()=>input.validity.valid&&/^\d+$/.test(input.value);
    const synchronize=()=>{
      const okay=valid();
      input.setAttribute("aria-invalid",String(!okay));
      save.disabled=!okay;
      if(okay)limit.value=input.value;
      feedback.textContent=okay?"":"Bitte eine ganze Zahl zwischen 256 und 2.048 MiB eingeben.";
      feedback.dataset.tone=okay?"":"error";
    };
    limit.oninput=()=>{input.value=limit.value;synchronize();};
    input.oninput=synchronize;
    save.onclick=()=>{if(valid())void this._wrStorageCall({action:"configure",max_mib:input.valueAsNumber});};
    controls.append(unit,save);
    body.append(heading,limit,controls,feedback,
      el("p","Der Speicherpool wächst bei Bedarf bis zur eingestellten Obergrenze.",{class:"wr-note"}));
    body.append(el("h3","Datenquellen & Aufbewahrung"));
    const list=el("div",null,{class:"wr-acc-list"});
    for(const pr of providers){
      const rows=pr.products.map(id=>products.get(id)).filter(Boolean);
      const issue=rows.some(r=>r.status_error)?"Teilweise fehlerhaft":null;
      list.append(accordion(this,{kind:"provider",id:pr.id,title:String(pr.id).toUpperCase(),bytes:pr.bytes_complete?mib(pr.actual_bytes):`≥ ${mib(pr.actual_bytes)}`,
        state:issue||(pr.implementation==="prepared"?"Vorbereitet":null),tone:issue?"warn":pr.implementation==="prepared"?"off":null,
        infoLabel:`Informationen zu ${pr.name}`,onInfo:t=>this._wrStorageProviderInfo(pr,t),
        build:panel=>{for(const row of rows)panel.append(accordion(this,{kind:"product",id:row.id,title:row.label.startsWith(String(pr.id).toUpperCase()+" · ")?row.label.slice(String(pr.id).length+3):row.label,
          bytes:mib(row.actual_bytes),state:row.status_error?"Fehler":!row.available?"Nicht verfügbar":row.enabled===false?"Deaktiviert":row.health==="stale"?"Veraltet":null,
          tone:row.status_error||row.health==="stale"?"warn":(!row.available||row.enabled===false)?"off":null,
          infoLabel:`Informationen zu ${row.label}`,onInfo:t=>this._wrStorageProductInfo(row,t),build:p2=>this._wrStorageProduct(p2,row)}));}}));
    }
    body.append(list);
    body.append(el("h3","Diagnose & Wartung"),el("p","Gültige Originale bleiben über Neustarts erhalten. Fehlende Historie wird nicht erfunden. RAM-Arbeitsdaten und physischer Plattenplatz sind vom Poollimit getrennt.",{class:"wr-note"}));
    const actions=el("div",null,{class:"wr-actions"});const refresh=el("button","Status aktualisieren",{type:"button"});refresh.onclick=()=>this._wrStorageLoad();
    const exp=el("button","Export2Git",{type:"button"});
    exp.onclick=async()=>{const node=this.shadowRoot.getElementById("wr-storage-action-status");if(node)node.textContent="Export läuft …";
      try{const result=await this._wrGitExportSnapshot({...s,schema:"weather_router.storage_diagnostics.v1"});
        if(node)node.textContent=this._wrValidGitExportReceipt?.(result)?`Export2Git erfolgreich: ${result.path}`:"Export abgeschlossen.";
        // Show the shared verified receipt (link + copy) above the modal.
        const root=this.shadowRoot,card=root.getElementById("wr-git-export-receipt"),dialog=root.getElementById("wr-storage-dialog");
        if(card&&dialog?.open&&!card.hidden)dialog.append(card);}
      catch(e){if(node)node.textContent=`Export fehlgeschlagen: ${e?.code||e?.message||"Verbindungsfehler"}`;}};
    const rollback=el("button","Rückfall auf 1.0.5.2 vorbereiten",{type:"button"});
    rollback.onclick=()=>{if(!window.confirm("Rückfall vorbereiten?\n\nDer Speicher wird geschlossen und die Wetterdaten werden geprüft an die Pfade von 1.0.5.2 (/config/.storage) zurückverschoben. Danach 1.0.5.2 per DRA installieren und neu starten. Ohne Rückfall übernimmt der nächste Start die Daten wieder nach /config/.cache."))return;
      void this._wrStorageCall({action:"prepare_rollback",confirm:true});};
    actions.append(refresh,exp,rollback);body.append(actions,el("div","",{id:"wr-storage-action-status",class:"wr-status",role:"status","aria-live":"polite"}));
  };
}

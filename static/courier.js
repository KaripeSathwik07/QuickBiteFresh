const token = window.location.hash.slice(1);
window.history.replaceState(null, "", window.location.pathname);
const start = document.getElementById("startSharing");
const stop = document.getElementById("stopSharing");
const status = document.getElementById("courierStatus");
let watch = null;
let lastSent = 0;
let generation = 0;
let latest = null;
let timer = null;
let pending = Promise.resolve();

async function sendLocation(data) {
    const response = await fetch("/courier/location", {
        method: "POST",
        headers: {"Content-Type": "application/json", "X-Courier-Token": token},
        body: JSON.stringify(data)
    });
    if (!response.ok) throw new Error("Sharing link expired or delivery is unavailable.");
}

if (!/^[A-Za-z0-9_-]{43}$/.test(token) || !navigator.geolocation) {
    start.disabled = true;
    status.textContent = "Open a valid courier link in a browser with location support.";
}
start.addEventListener("click", () => {
    const current = ++generation;
    start.disabled = true;
    stop.disabled = false;
    status.textContent = "Waiting for location permission…";
    const publish = () => {
        if (current !== generation || !latest || Date.now() - lastSent < 10000) return;
        lastSent = Date.now();
        const location = latest;
        pending = pending.catch(() => {}).then(() => sendLocation(location))
            .then(() => { if (current === generation) status.textContent = "Location sharing is active."; })
            .catch(error => { if (current === generation) status.textContent = error.message; });
    };
    timer = setInterval(publish, 15000);
    watch = navigator.geolocation.watchPosition(position => {
        const {latitude, longitude, accuracy} = position.coords;
        latest = {latitude, longitude, accuracy};
        publish();
    }, error => {
        clearInterval(timer);
        latest = null;
        status.textContent = "Location unavailable. Check browser permissions.";
        if (watch !== null) navigator.geolocation.clearWatch(watch);
        watch = null;
        generation++;
        start.disabled = false;
        stop.disabled = true;
    }, {enableHighAccuracy: true, maximumAge: 5000, timeout: 15000});
});
stop.addEventListener("click", async () => {
    generation++;
    clearInterval(timer);
    latest = null;
    if (watch !== null) navigator.geolocation.clearWatch(watch);
    watch = null;
    stop.disabled = true;
    try {
        await pending.catch(() => {});
        await sendLocation({stop: true});
        status.textContent = "Location sharing stopped.";
    } catch (_) {
        status.textContent = "Sharing stopped on this device. The last location expires after two minutes.";
    }
    start.disabled = false;
});

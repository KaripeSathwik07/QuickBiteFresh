const trackingForm = document.querySelector(".tracking-card form");
const currentStatus = document.getElementById("trackingCurrent");
const steps = [...document.querySelectorAll(".tracking-steps li")];
let lastStatus = currentStatus.textContent.trim().split(" · ").pop();
const terminal = status => status === "Delivered" || status === "Cancelled";

async function refreshTracking() {
    if (terminal(lastStatus) || document.hidden) return;
    try {
        const response = await fetch("/track-order/status", {
            method: "POST",
            headers: {"Content-Type": "application/json", "X-CSRF-Token": trackingForm.elements.csrf_token.value},
            body: JSON.stringify({order_id: trackingForm.elements.order_id.value, phone: trackingForm.elements.phone.value})
        });
        if (!response.ok) return;
        const result = await response.json();
        const locationBox = document.getElementById("courierLocation");
        locationBox.hidden = !result.location;
        if (result.location) {
            const {latitude, longitude, accuracy} = result.location;
            document.getElementById("locationMap").href =
                "https://www.openstreetmap.org/?mlat=" + latitude + "&mlon=" + longitude + "#map=16/" + latitude + "/" + longitude;
            document.getElementById("locationAccuracy").textContent = "Live courier location · accuracy about " + Math.round(accuracy) + " m";
        }
        if (result.status === lastStatus) return;
        lastStatus = result.status;
        currentStatus.textContent = "Current status · " + lastStatus;
        if (lastStatus === "Cancelled") {
            const list = document.querySelector(".tracking-steps");
            const notice = document.createElement("p");
            notice.textContent = "This order has been cancelled.";
            list.replaceWith(notice);
            return;
        }
        const currentIndex = steps.findIndex(step => step.dataset.status === lastStatus);
        steps.forEach((step, index) => {
            step.classList.toggle("step-complete", index <= currentIndex);
            step.textContent = step.dataset.status + (index === currentIndex ? " · Current" : "");
        });
    } catch (_) {
        // The next refresh will retry.
    }
}
refreshTracking();
setInterval(refreshTracking, 30000);

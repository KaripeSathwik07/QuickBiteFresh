document.querySelectorAll(".reorder-form").forEach(form => {
    form.addEventListener("submit", async event => {
        event.preventDefault();
        const button = form.querySelector("button");
        const message = form.querySelector(".reorder-message");
        button.disabled = true;
        message.textContent = "";
        try {
            const response = await fetch(form.action, {
                method: "POST",
                body: new FormData(form)
            });
            const result = await response.json();
            if (!response.ok) throw new Error(result.error || "Unable to reorder.");
            let cart;
            try {
                cart = JSON.parse(sessionStorage.getItem("quickbiteCart") || "[]");
                if (!Array.isArray(cart)) cart = [];
            } catch (_) {
                throw new Error("Browser storage is unavailable. Please add items from the menu.");
            }
            let limited = false;
            result.items.forEach(item => {
                const existing = cart.find(entry => entry.name === item.name);
                if (existing) {
                    const quantity = existing.quantity + item.quantity;
                    if (quantity > 99) limited = true;
                    existing.quantity = Math.min(quantity, 99);
                    existing.price = item.price;
                } else {
                    cart.push(item);
                }
            });
            try {
                sessionStorage.setItem("quickbiteCart", JSON.stringify(cart));
            } catch (_) {
                throw new Error("Browser storage is unavailable. Please add items from the menu.");
            }
            if (result.skipped || limited) {
                alert("Some items were unavailable or exceeded the quantity limit.");
            }
            window.location.href = form.dataset.home + "?cart=1";
        } catch (error) {
            message.textContent = error.message || "Unable to reorder. Please try again.";
        } finally {
            button.disabled = false;
        }
    });
});

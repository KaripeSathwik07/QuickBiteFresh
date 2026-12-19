const searchInput = document.getElementById("restaurantSearch");
const searchForm = document.getElementById("restaurantSearchForm");
const searchMessage = document.getElementById("searchMessage");
const restaurantCards = [...document.querySelectorAll(".restaurant-card")];
const categoryButtons = [...document.querySelectorAll(".cuisine-filter")];
let selectedCategory = "All";
const sortControl = document.getElementById("restaurantSort");
sortControl.addEventListener("change", () => {
    const grid = document.getElementById("restaurantGrid");
    const sorted = [...restaurantCards].sort((a, b) => {
        if (sortControl.value === "rating") return Number(b.dataset.rating) - Number(a.dataset.rating);
        if (sortControl.value === "time") return Number(a.dataset.time) - Number(b.dataset.time);
        return restaurantCards.indexOf(a) - restaurantCards.indexOf(b);
    });
    sorted.forEach(card => grid.appendChild(card.closest(".restaurant-tile")));
});

function filterRestaurants() {
    const query = searchInput.value.toLowerCase().trim();
    let count = 0;
    restaurantCards.forEach(card => {
        const matches = (selectedCategory === "All" || card.dataset.category === selectedCategory) &&
            card.dataset.search.toLowerCase().includes(query);
        card.closest(".restaurant-tile").hidden = !matches;
        if (matches) count++;
    });
    document.getElementById("resultCount").textContent = count + (count === 1 ? " restaurant" : " restaurants");
    searchMessage.textContent = count === 0 ? "No restaurants found. Try another search or cuisine." : "";
}

categoryButtons.forEach(button => {
    button.addEventListener("click", () => {
        selectedCategory = button.dataset.category;
        categoryButtons.forEach(item => {
            const active = item === button;
            item.classList.toggle("active", active);
            item.setAttribute("aria-pressed", String(active));
        });
        filterRestaurants();
    });
});
searchInput.addEventListener("input", filterRestaurants);
searchForm.addEventListener("submit", event => {
    event.preventDefault();
    filterRestaurants();
    document.getElementById("restaurants").scrollIntoView({behavior: "smooth", block: "start"});
});

// Restaurant details and individual menus
function openRestaurant(name) {
    const restaurants = restaurantData;

    const restaurant = restaurants[name];

    if (!restaurant) return;

    const image = document.getElementById("detailImage");
    image.src = restaurantImages[name];
    image.alt = name + " food";
    document.getElementById("detailName").textContent = name;
    document.getElementById("detailCuisine").textContent = restaurant.cuisine;
    document.getElementById("detailRating").textContent = restaurant.rating;

    const menuContainer = document.getElementById("menuItems");
    menuContainer.innerHTML = "";

    restaurant.menu.forEach(item => {
        const menuItem = document.createElement("div");
        menuItem.className = "menu-item";
        menuItem.dataset.vegetarian = String(item.vegetarian === true);

        const details = document.createElement("div");

        const title = document.createElement("h4");
        title.textContent = item.name + (item.vegetarian ? " · Veg" : "");

        const description = document.createElement("p");
        description.textContent = item.description;

        const price = document.createElement("strong");
        price.textContent = "₹" + item.price;

        const addButton = document.createElement("button");
        addButton.textContent = item.available ? "Add" : "Sold out";
        addButton.disabled = !item.available;
        addButton.addEventListener("click", () => {
            addToCart(item.name, item.price);
        });

        details.append(title, description, price);
        menuItem.append(details, addButton);
        menuContainer.appendChild(menuItem);
    });

    document.getElementById("vegetarianOnly").checked = false;
    showPage("restaurantDetails");

    window.scrollTo(0, 0);
}

document.getElementById("vegetarianOnly").addEventListener("change", event => {
    document.querySelectorAll("#menuItems .menu-item").forEach(item => {
        item.hidden = event.target.checked && item.dataset.vegetarian !== "true";
    });
});

// Back to restaurants
function closeRestaurant() {
    goHome();

    window.scrollTo(0, 0);
}

// Shopping cart

let cart = [];
let appliedCoupon = "";
let couponDiscount = 0;
try {
    const saved = JSON.parse(sessionStorage.getItem("quickbiteCart") || "[]");
    if (Array.isArray(saved)) {
        cart = saved.filter(item => item && typeof item.name === "string" &&
            Number.isFinite(item.price) && Number.isInteger(item.quantity) &&
            item.quantity > 0 && item.quantity <= 99);
    }
} catch (_) {
    // Shopping still works if browser storage is unavailable.
}

// Refresh saved cart prices from the current menu when the page loads.
const currentMenuPrices = new Map(Object.values(restaurantData).flatMap(restaurant =>
    restaurant.menu.map(item => [item.name, item.price])));
cart.forEach(item => {
    if (currentMenuPrices.has(item.name)) item.price = currentMenuPrices.get(item.name);
});

function addToCart(itemName, price) {
    const existingItem = cart.find(item => item.name === itemName);

    if (existingItem) {
        if (existingItem.quantity >= 99) {
            alert("You can add up to 99 of each item.");
            return;
        }
        existingItem.quantity++;
    } else {
        cart.push({
            name: itemName,
            price: price,
            quantity: 1
        });
    }

    updateCartCount();
    alert(itemName + " added to cart!");
}

function updateCartCount() {
    appliedCoupon = "";
    couponDiscount = 0;
    const couponMessage = document.getElementById("couponMessage");
    if (couponMessage) couponMessage.textContent = "";
    try {
        sessionStorage.setItem("quickbiteCart", JSON.stringify(cart));
    } catch (_) {
        // Browser storage is optional.
    }
    const count = cart.reduce((total, item) => total + item.quantity, 0);

    document.getElementById("cartCount").textContent = count;
}

function openCart() {
    showPage("cartSection");

    displayCart();
    window.scrollTo(0, 0);
}

function closeCart() {
    goHome();

    window.scrollTo(0, 0);
}

function displayCart() {
    const cartItems = document.getElementById("cartItems");
    const cartTotal = document.getElementById("cartTotal");

    document.getElementById("checkoutButton").disabled = cart.length === 0;
    cartItems.innerHTML = "";

    if (cart.length === 0) {
        cartItems.textContent = "Your cart is empty!";
        cartTotal.textContent = "Total: ₹0";
        return;
    }

    let total = 0;

    cart.forEach((item, index) => {
        total += item.price * item.quantity;

        const row = document.createElement("div");
        row.className = "menu-item";

        const details = document.createElement("div");
        details.textContent =
            `${item.name} — ₹${item.price} × ${item.quantity}`;

        const removeButton = document.createElement("button");
        removeButton.textContent = "Remove";
        removeButton.addEventListener("click", () => {
            cart.splice(index, 1);
            updateCartCount();
            displayCart();
        });

        const controls = document.createElement("div");
        controls.className = "quantity-controls";
        const decrease = document.createElement("button");
        decrease.type = "button";
        decrease.textContent = "−";
        decrease.setAttribute("aria-label", "Decrease " + item.name);
        decrease.disabled = item.quantity <= 1;
        decrease.addEventListener("click", () => {
            if (item.quantity > 1) item.quantity--;
            updateCartCount();
            displayCart();
        });
        const increase = document.createElement("button");
        increase.type = "button";
        increase.textContent = "+";
        increase.setAttribute("aria-label", "Increase " + item.name);
        increase.disabled = item.quantity >= 99;
        increase.addEventListener("click", () => {
            if (item.quantity < 99) item.quantity++;
            updateCartCount();
            displayCart();
        });
        controls.append(decrease, increase, removeButton);
        row.append(details, controls);
        cartItems.appendChild(row);
    });

    cartTotal.textContent = "Total: ₹" + total;
}

// Show one shopping step at a time.
function showPage(pageId) {
    ["homePage", "restaurantDetails", "cartSection", "checkoutSection", "confirmationSection"].forEach(id => {
        const page = document.getElementById(id);
        page.hidden = id !== pageId;
        page.style.display = id === pageId ? "block" : "none";
    });
    window.scrollTo(0, 0);
}

function goHome() {
    showPage("homePage");
}

function money(amount) {
    return "₹" + amount.toLocaleString("en-IN");
}

let slotsLoaded = false;
let slotsLoading = false;
const deliverySchedule = document.getElementById("deliverySchedule");
const scheduleHelp = document.getElementById("scheduleHelp");

async function loadDeliverySlots(force = false) {
    if (slotsLoading || (slotsLoaded && !force)) return;
    slotsLoading = true;
    const previous = deliverySchedule.value;
    try {
        const response = await fetch("/delivery-slots", {cache: "no-store"});
        if (!response.ok) throw new Error("Could not load times");
        const result = await response.json();
        deliverySchedule.replaceChildren(new Option("As soon as possible", ""));
        const groups = new Map();
        result.slots.forEach(slot => {
            if (!groups.has(slot.day)) {
                const group = document.createElement("optgroup");
                group.label = slot.day;
                groups.set(slot.day, group);
                deliverySchedule.appendChild(group);
            }
            groups.get(slot.day).appendChild(new Option(slot.label, slot.value));
        });
        if (previous && !result.slots.some(slot => slot.value === previous)) {
            const option = new Option("Choose another delivery time", "unavailable", true, true);
            option.disabled = true;
            deliverySchedule.appendChild(option);
            deliverySchedule.value = "unavailable";
        } else {
            deliverySchedule.value = previous;
        }
        scheduleHelp.textContent = "Choose a later time in India Standard Time (IST).";
        slotsLoaded = true;
    } catch (_) {
        scheduleHelp.textContent = "Delivery times could not be loaded. Return to checkout to retry.";
    } finally {
        slotsLoading = false;
    }
}

function formatDeliveryTime(value) {
    if (!value) return "As soon as possible";
    return new Intl.DateTimeFormat("en-IN", {
        timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short"
    }).format(new Date(value)) + " IST";
}

function checkout() {
    if (cart.length === 0) {
        alert("Your cart is empty!");
        return;
    }

    const summary = document.getElementById("summaryItems");
    summary.replaceChildren();
    let subtotal = 0;
    cart.forEach(item => {
        const amount = item.price * item.quantity;
        subtotal += amount;
        const row = document.createElement("div");
        row.className = "price-line";
        const label = document.createElement("span");
        label.textContent = item.name + " × " + item.quantity;
        const price = document.createElement("span");
        price.textContent = money(amount);
        row.append(label, price);
        summary.appendChild(row);
    });
    document.getElementById("summarySubtotal").textContent = money(subtotal);
    document.getElementById("summaryFee").textContent = money(deliveryFee);
    document.getElementById("discountLine").hidden = !couponDiscount;
    document.getElementById("summaryDiscount").textContent = "−" + money(couponDiscount);
    document.getElementById("summaryTotal").textContent = money(subtotal + deliveryFee - couponDiscount);
    document.getElementById("checkoutError").textContent = "";
    showPage("checkoutSection");
    loadDeliverySlots();
}

const savedAddress = document.getElementById("savedAddress");
if (savedAddress) {
    savedAddress.addEventListener("change", () => {
        if (savedAddress.value) document.getElementById("deliveryAddress").value = savedAddress.value;
    });
}

document.getElementById("couponCode").addEventListener("input", () => {
    if (appliedCoupon) {
        appliedCoupon = "";
        couponDiscount = 0;
        document.getElementById("couponMessage").textContent = "Apply the new code to use it.";
        checkout();
    }
});
document.getElementById("applyCoupon").addEventListener("click", async () => {
    const input = document.getElementById("couponCode");
    const message = document.getElementById("couponMessage");
    const button = document.getElementById("applyCoupon");
    const code = input.value.trim();
    const snapshot = JSON.stringify(cart);
    appliedCoupon = "";
    couponDiscount = 0;
    checkout();
    if (!code) { message.textContent = "Enter an offer code."; return; }
    button.disabled = true;
    try {
        const response = await fetch("/offers/quote", {
            method: "POST",
            headers: {"Content-Type": "application/json", "X-CSRF-Token": checkoutCsrf},
            body: JSON.stringify({coupon: code, items: cart.map(({name, quantity}) => ({name, quantity}))})
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "Could not apply offer.");
        if (snapshot !== JSON.stringify(cart) || input.value.trim() !== code) return;
        appliedCoupon = result.coupon;
        couponDiscount = result.discount;
        input.value = result.coupon;
        message.textContent = result.coupon + " applied. You saved " + money(result.discount) + ".";
        checkout();
    } catch (error) {
        message.textContent = error.message || "Could not apply offer.";
    } finally {
        button.disabled = false;
    }
});

let razorpayLoading;
function loadRazorpay() {
    if (window.Razorpay) return Promise.resolve();
    if (!razorpayLoading) {
        razorpayLoading = new Promise((resolve, reject) => {
            const script = document.createElement("script");
            script.src = "https://checkout.razorpay.com/v1/checkout.js";
            script.onload = () => window.Razorpay ? resolve() : reject(new Error("Payment checkout could not load."));
            script.onerror = () => reject(new Error("Payment checkout could not load."));
            document.head.appendChild(script);
        }).catch(error => { razorpayLoading = null; throw error; });
    }
    return razorpayLoading;
}

function payOnline(order) {
    return new Promise((resolve, reject) => {
        const checkout = new window.Razorpay({
            key: order.checkout.key, order_id: order.checkout.order_id,
            amount: order.checkout.amount, currency: order.checkout.currency,
            name: "QuickBite", description: "Order " + order.order_id,
            prefill: {name: order.name, contact: order.phone},
            handler: async payment => {
                try {
                    const response = await fetch("/payments/verify", {
                        method: "POST",
                        headers: {"Content-Type": "application/json", "X-CSRF-Token": checkoutCsrf},
                        body: JSON.stringify({order_id: order.order_id, payment_id: payment.razorpay_payment_id,
                            signature: payment.razorpay_signature})
                    });
                    const result = await response.json();
                    resolve(response.ok && result.status === "paid" ? "paid" : "pending");
                } catch (_) {
                    resolve("pending");
                }
            },
            modal: {ondismiss: () => reject(new Error("Payment closed. Order reference: " + order.order_id))}
        });
        checkout.open();
    });
}

document.getElementById("checkoutForm").addEventListener("submit", async function(event) {
    event.preventDefault();
    if (!cart.length) {
        openCart();
        return;
    }
    const form = event.currentTarget;
    const error = document.getElementById("checkoutError");
    if (deliverySchedule.value === "unavailable") {
        error.textContent = "Choose another delivery time.";
        return;
    }
    const button = document.getElementById("placeOrderButton");
    error.textContent = "";
    button.disabled = true;
    button.textContent = "Placing order…";
    try {
        if (form.elements.payment_method.value === "online") await loadRazorpay();
        const response = await fetch("/place-order", {
            method: "POST",
            headers: {"Content-Type": "application/json", "X-CSRF-Token": checkoutCsrf},
            body: JSON.stringify({
                name: form.elements.name.value,
                phone: form.elements.phone.value,
                address: form.elements.address.value,
                delivery_instructions: form.elements.delivery_instructions.value,
                scheduled_for: deliverySchedule.value,
                payment_method: form.elements.payment_method.value,
                coupon: appliedCoupon,
                expected_subtotal: cart.reduce((sum, item) => sum + item.price * item.quantity, 0),
                items: cart.map(item => ({name: item.name, quantity: item.quantity}))
            })
        });
        const order = await response.json();
        if (!response.ok) {
            if (order.error && order.error.includes("delivery time")) loadDeliverySlots(true);
            throw new Error(order.error || "Unable to place your order.");
        }
        const paymentState = order.checkout ? await payOnline(order) : "cash";
        document.querySelector("#confirmationSection h2").textContent =
            paymentState === "pending" ? "Payment confirmation pending" : "Thank you for your order!";
        document.getElementById("confirmationMessage").textContent =
            "Order reference: " + order.order_id;
        const details = document.getElementById("confirmationDetails");
        details.replaceChildren();
        [
            "Customer: " + order.name,
            "Phone: " + order.phone,
            "Deliver to: " + order.address,
            ...order.items.map(item => item.name + " × " + item.quantity + " — " + money(item.price * item.quantity)),
            "Delivery fee: " + money(order.delivery_fee),
            ...(order.discount ? ["Offer " + order.coupon + ": −" + money(order.discount)] : []),
            "Delivery time: " + formatDeliveryTime(order.scheduled_for),
            "Payment: " + (paymentState === "cash" ? "Cash on delivery" : paymentState === "paid" ? "Paid online" : "Awaiting confirmation. Keep your order reference."),
            "Total payable: " + money(order.total)
        ].forEach(text => {
            const line = document.createElement("p");
            line.textContent = text;
            details.appendChild(line);
        });
        cart = [];
        updateCartCount();
        form.reset();
        document.getElementById("couponCode").value = "";
        showPage("confirmationSection");
    } catch (problem) {
        error.textContent = problem.message || "Could not connect. Please try again.";
    } finally {
        button.disabled = false;
        button.textContent = "Place Order";
    }
});

updateCartCount();

if (new URLSearchParams(window.location.search).get("cart") === "1") {
    openCart();
    window.history.replaceState(null, "", window.location.pathname);
}


document.querySelectorAll(".save-restaurant-form").forEach(form => {
    form.addEventListener("submit", async event => {
        event.preventDefault();
        const button = form.querySelector("button");
        const state = form.elements.saved;
        const message = document.getElementById("saveMessage");
        button.disabled = true;
        try {
            const response = await fetch(form.action, {
                method: "POST",
                headers: {"Content-Type": "application/json", "X-CSRF-Token": form.elements.csrf_token.value},
                body: JSON.stringify({restaurant: form.dataset.restaurant, saved: state.value})
            });
            if (!response.ok) throw new Error("Could not save");
            const result = await response.json();
            state.value = result.saved ? "0" : "1";
            button.classList.toggle("is-saved", result.saved);
            button.setAttribute("aria-pressed", String(result.saved));
            message.textContent = form.dataset.restaurant + (result.saved ? " saved." : " removed from saved restaurants.");
        } catch {
            message.textContent = "Could not update saved restaurants. Reload the page and try again.";
        } finally {
            button.disabled = false;
        }
    });
});

const selectedRestaurant = new URLSearchParams(window.location.search).get("restaurant");
if (selectedRestaurant && Object.prototype.hasOwnProperty.call(restaurantData, selectedRestaurant)) {
    openRestaurant(selectedRestaurant);
    window.history.replaceState(null, "", window.location.pathname);
}


let rooms = [];
let bookings = [];
let issues = [];
let staffList = [];

const $ = (id) => document.getElementById(id);

async function api(url, options = {}) {
    const response = await fetch(url, options);
    const data = await response.json();

    if (!response.ok) {
        throw new Error(data.error || "Something went wrong.");
    }

    return data;
}

function showMessage(id, message, success = true) {
    const element = $(id);
    element.textContent = message;
    element.className = "message " + (success ? "success" : "error");
}

function escapeHTML(value) {
    return String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[char]);
}

function setCurrentDate() {
    $("currentDate").textContent =
        new Date().toLocaleDateString("en-IN", {
            day: "numeric",
            month: "long",
            year: "numeric"
        });

    $("bookingDate").min =
        new Date().toLocaleDateString("en-CA");
}

async function loadData() {
    try {
        const data = await api("/api/data");

        rooms = data.rooms;
        bookings = data.bookings;
        issues = data.issues;
        staffList = data.staff;

        renderDashboard();
        renderRooms();
        renderBookings();
        renderIssues();
        populateRoomDropdowns();

    } catch (error) {
        alert("Unable to load project data: " + error.message);
    }
}

function renderDashboard() {
    $("totalRooms").textContent = rooms.length;
    $("totalBookings").textContent =
        bookings.filter(b => b.status !== "Cancelled").length;
    $("totalIssues").textContent = issues.length;
    $("pendingIssues").textContent =
        issues.filter(i => i.status !== "Resolved").length;
}

function renderRooms() {
    const search = $("roomSearch").value.toLowerCase();
    const floor = $("floorFilter").value;
    const capacity = Number($("capacityFilter").value) || 0;

    const filtered = rooms.filter(room => {
        const matchesSearch =
            room.name.toLowerCase().includes(search) ||
            room.building.toLowerCase().includes(search) ||
            room.facilities.toLowerCase().includes(search);

        const matchesFloor =
            !floor || String(room.floor) === floor;

        const matchesCapacity =
            room.capacity >= capacity;

        return matchesSearch && matchesFloor && matchesCapacity;
    });

    if (!filtered.length) {
        $("roomsContainer").innerHTML =
            '<p class="empty-message">No classrooms found.</p>';
        return;
    }

    $("roomsContainer").innerHTML = filtered.map(room => {
        const facilities = room.facilities
            ? room.facilities.split(",").filter(Boolean)
            : [];

        return `
            <div class="room-card">
                <h3>${escapeHTML(room.name)}</h3>
                <p>Building: ${escapeHTML(room.building)}</p>
                <p>Floor: ${room.floor}</p>
                <p>Capacity: ${room.capacity} students</p>

                <div class="facilities">
                    ${facilities.map(f =>
                        `<span class="facility-tag">${escapeHTML(f)}</span>`
                    ).join("")}
                </div>

                <div class="card-actions">
                    <button class="edit-btn"
                        onclick="editRoom(${room.id})">Edit</button>

                    <button class="delete-btn"
                        onclick="deleteRoom(${room.id})">Delete</button>
                </div>
            </div>
        `;
    }).join("");
}

function populateRoomDropdowns() {
    const options = rooms.map(room =>
        `<option value="${room.id}">${escapeHTML(room.name)}</option>`
    ).join("");

    $("bookingRoom").innerHTML =
        '<option value="">Select Classroom</option>' + options;

    $("issueRoom").innerHTML =
        '<option value="">Select Classroom</option>' +
        rooms.map(room =>
            `<option value="${escapeHTML(room.name)}">${escapeHTML(room.name)}</option>`
        ).join("");
}

function renderBookings() {
    const body = $("bookingsTable");

    if (!bookings.length) {
        body.innerHTML =
            '<tr><td colspan="7">No bookings available.</td></tr>';
        return;
    }

    body.innerHTML = bookings.map(booking => `
        <tr>
            <td>${escapeHTML(booking.room_name || "Unknown")}</td>
            <td>${escapeHTML(booking.organizer)}</td>
            <td>${escapeHTML(booking.purpose)}</td>
            <td>${escapeHTML(booking.date)}</td>
            <td>${escapeHTML(booking.start_time)} - ${escapeHTML(booking.end_time)}</td>
            <td>
                <span class="status">${escapeHTML(booking.status)}</span>
            </td>
            <td>
                ${booking.status !== "Cancelled"
                    ? `<button class="cancel-btn"
                        onclick="cancelBooking(${booking.id})">
                        Cancel
                       </button>`
                    : "—"}
            </td>
        </tr>
    `).join("");
}

function renderIssues() {
    const container = $("issuesContainer");

    if (!issues.length) {
        container.innerHTML =
            '<p class="empty-message">No maintenance issues reported.</p>';
        return;
    }

    container.innerHTML = issues.map(issue => `
        <div class="issue-card">
            <h3>${escapeHTML(issue.title)}</h3>
            <p>Classroom: ${escapeHTML(issue.room)}</p>
            <p>Category: ${escapeHTML(issue.category)}</p>
            <p>Priority: ${escapeHTML(issue.priority)}</p>
            <p>Description: ${escapeHTML(issue.description || "No description")}</p>

            ${issue.image
                ? `<img class="issue-image"
                    src="${escapeHTML(issue.image)}"
                    alt="Issue image">`
                : ""}

            <p>Assigned Staff: ${escapeHTML(issue.staff)}</p>

            <label>Assign Staff</label>
            <select id="staff-${issue.id}"
                onchange="updateIssue(${issue.id})">
                <option value="Not assigned"
                    ${issue.staff === "Not assigned" ? "selected" : ""}>
                    Not assigned
                </option>

                ${staffList.map(person => `
                    <option value="${escapeHTML(person)}"
                        ${issue.staff === person ? "selected" : ""}>
                        ${escapeHTML(person)}
                    </option>
                `).join("")}
            </select>

            <label>Maintenance Status</label>
            <select id="status-${issue.id}"
                onchange="updateIssue(${issue.id})">
                ${["Reported", "Assigned", "In Progress", "Resolved"]
                    .map(status => `
                        <option value="${status}"
                            ${issue.status === status ? "selected" : ""}>
                            ${status}
                        </option>
                    `).join("")}
            </select>

            <p>Status: <strong>${escapeHTML(issue.status)}</strong></p>
        </div>
    `).join("");
}

// ADD OR EDIT CLASSROOM

function openRoomModal(room = null) {
    $("roomForm").reset();
    $("roomMessage").textContent = "";

    $("roomId").value = room ? room.id : "";
    $("roomModalTitle").textContent =
        room ? "Edit Classroom" : "Add Classroom";

    if (room) {
        $("roomName").value = room.name;
        $("building").value = room.building;
        $("floor").value = room.floor;
        $("capacity").value = room.capacity;

        const selectedFacilities = room.facilities.split(",");

        document.querySelectorAll(
            'input[name="facilities"]'
        ).forEach(input => {
            input.checked = selectedFacilities.includes(input.value);
        });
    }

    $("roomModal").classList.remove("hidden");
}

function closeRoomModal() {
    $("roomModal").classList.add("hidden");
}

function editRoom(id) {
    const room = rooms.find(r => r.id === id);
    if (room) openRoomModal(room);
}

async function deleteRoom(id) {
    if (!confirm("Are you sure you want to delete this classroom?")) {
        return;
    }

    try {
        await api(`/api/rooms/${id}`, {
            method: "DELETE"
        });

        alert("Classroom deleted successfully.");
        await loadData();

    } catch (error) {
        alert(error.message);
    }
}

$("roomForm").addEventListener("submit", async event => {
    event.preventDefault();

    const id = $("roomId").value;

    const facilities = Array.from(
        document.querySelectorAll(
            'input[name="facilities"]:checked'
        )
    ).map(input => input.value);

    const payload = {
        name: $("roomName").value.trim(),
        building: $("building").value.trim(),
        floor: $("floor").value,
        capacity: $("capacity").value,
        facilities
    };

    try {
        await api(id ? `/api/rooms/${id}` : "/api/rooms", {
            method: id ? "PUT" : "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify(payload)
        });

        closeRoomModal();
        alert(id ? "Classroom updated!" : "Classroom added!");
        await loadData();

    } catch (error) {
        showMessage("roomMessage", error.message, false);
    }
});

// CLASSROOM BOOKING

$("bookingForm").addEventListener("submit", async event => {
    event.preventDefault();

    const payload = {
        room_id: $("bookingRoom").value,
        organizer: $("organizer").value.trim(),
        purpose: $("purpose").value.trim(),
        date: $("bookingDate").value,
        start_time: $("startTime").value,
        end_time: $("endTime").value
    };

    try {
        await api("/api/bookings", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify(payload)
        });

        showMessage(
            "bookingMessage",
            "Classroom booked successfully!"
        );

        $("bookingForm").reset();
        setCurrentDate();
        await loadData();

    } catch (error) {
        showMessage("bookingMessage", error.message, false);
    }
});

async function cancelBooking(id) {
    if (!confirm("Cancel this booking?")) return;

    try {
        await api(`/api/bookings/${id}`, {
            method: "PATCH"
        });

        alert("Booking cancelled.");
        await loadData();

    } catch (error) {
        alert(error.message);
    }
}

// MAINTENANCE ISSUE REPORT

$("issueForm").addEventListener("submit", async event => {
    event.preventDefault();

    const formData = new FormData($("issueForm"));

    try {
        await api("/api/issues", {
            method: "POST",
            body: formData
        });

        showMessage(
            "issueMessage",
            "Maintenance issue submitted successfully!"
        );

        $("issueForm").reset();
        await loadData();

    } catch (error) {
        showMessage("issueMessage", error.message, false);
    }
});

// STAFF ASSIGNMENT AND STATUS

async function updateIssue(id) {
    const payload = {
        staff: $(`staff-${id}`).value,
        status: $(`status-${id}`).value
    };

    try {
        await api(`/api/issues/${id}`, {
            method: "PATCH",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify(payload)
        });

        await loadData();

    } catch (error) {
        alert(error.message);
    }
}

// TAB NAVIGATION

document.querySelectorAll(".tab").forEach(button => {
    button.addEventListener("click", () => {
        document.querySelectorAll(".tab").forEach(tab =>
            tab.classList.remove("active")
        );

        document.querySelectorAll(".content-section").forEach(section =>
            section.classList.add("hidden")
        );

        button.classList.add("active");

        $(button.dataset.section).classList.remove("hidden");
    });
});

// FILTERS

$("roomSearch").addEventListener("input", renderRooms);
$("floorFilter").addEventListener("change", renderRooms);
$("capacityFilter").addEventListener("input", renderRooms);

// MODAL BUTTONS

$("addRoomBtn").addEventListener("click", () => openRoomModal());
$("closeModalBtn").addEventListener("click", closeRoomModal);

$("roomModal").addEventListener("click", event => {
    if (event.target === $("roomModal")) {
        closeRoomModal();
    }
});

// START APPLICATION

document.addEventListener("DOMContentLoaded", () => {
    setCurrentDate();
    loadData();
});

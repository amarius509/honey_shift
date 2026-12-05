async function checkServer() {
    try {
        const response = await fetch("/api/ping");

        if (!response.ok) {
            throw new Error("Server error");
        }

        const data = await response.json();

        document.getElementById("status").textContent =
            data.message;

    } catch (error) {
        document.getElementById("status").textContent =
            "Backend connection failed";
    }
}
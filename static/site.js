const menuButton = document.querySelector(".menu-toggle");
const menu = document.getElementById("primary-nav");

if (menuButton && menu) {
    const mobile = window.matchMedia("(max-width: 585px)");

    function updateMenu() {
        menuButton.hidden = !mobile.matches;
        menuButton.setAttribute("aria-expanded", "false");
        menu.hidden = mobile.matches;
    }

    menuButton.addEventListener("click", () => {
        menu.hidden = !menu.hidden;
        menuButton.setAttribute("aria-expanded", String(!menu.hidden));
    });

    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && mobile.matches && !menu.hidden) {
            menu.hidden = true;
            menuButton.setAttribute("aria-expanded", "false");
            menuButton.focus();
        }
    });

    mobile.addEventListener("change", updateMenu);
    updateMenu();
}


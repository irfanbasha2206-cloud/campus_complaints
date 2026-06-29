function initPasswordMatchValidation(formId, passwordId, confirmId, submitId) {
    const form = document.getElementById(formId);
    const passwordInput = document.getElementById(passwordId);
    const confirmInput = document.getElementById(confirmId);
    const submitButton = document.getElementById(submitId);

    if (!form || !passwordInput || !confirmInput || !submitButton) {
        return;
    }

    function validatePasswords() {
        const passwordsMatch = passwordInput.value === confirmInput.value;
        confirmInput.classList.toggle("is-invalid", !passwordsMatch && confirmInput.value.length > 0);
        submitButton.disabled = !passwordsMatch;
        return passwordsMatch;
    }

    passwordInput.addEventListener("input", validatePasswords);
    confirmInput.addEventListener("input", validatePasswords);

    form.addEventListener("submit", function (event) {
        if (!validatePasswords()) {
            event.preventDefault();
        }
    });

    validatePasswords();
}

function initImagePreview(inputId, previewId, wrapperId) {
    const fileInput = document.getElementById(inputId);
    const previewImage = document.getElementById(previewId);
    const previewWrapper = document.getElementById(wrapperId);

    if (!fileInput || !previewImage || !previewWrapper) {
        return;
    }

    fileInput.addEventListener("change", function () {
        const file = fileInput.files[0];

        if (!file) {
            previewImage.src = "";
            previewWrapper.classList.add("d-none");
            return;
        }

        const reader = new FileReader();
        reader.onload = function (event) {
            previewImage.src = event.target.result;
            previewWrapper.classList.remove("d-none");
        };
        reader.readAsDataURL(file);
    });
}

document.addEventListener("DOMContentLoaded", function () {
    const flashAlerts = document.querySelectorAll(".flash-alert");
    flashAlerts.forEach(function (alert) {
        setTimeout(function () {
            const closeButton = alert.querySelector(".btn-close");
            if (closeButton) {
                closeButton.click();
            } else {
                alert.remove();
            }
        }, 5000);
    });
});

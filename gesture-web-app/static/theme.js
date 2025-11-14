// Theme Management
(function() {
    const darkModeToggle = document.getElementById('darkModeToggle');
    const app = document.getElementById('app');
    
    // Check for saved theme preference or default to light mode
    const currentTheme = localStorage.getItem('theme') || 'light';
    
    // Apply saved theme on load
    if (currentTheme === 'dark') {
        app.setAttribute('data-theme', 'dark');
        if (darkModeToggle) {
            darkModeToggle.checked = true;
        }
    }
    
    // Theme toggle handler
    if (darkModeToggle) {
        darkModeToggle.addEventListener('change', function() {
            if (this.checked) {
                app.setAttribute('data-theme', 'dark');
                localStorage.setItem('theme', 'dark');
            } else {
                app.setAttribute('data-theme', 'light');
                localStorage.setItem('theme', 'light');
            }
        });
    }
})();

// Tab Switching
document.addEventListener('DOMContentLoaded', function() {
    const navItems = document.querySelectorAll('.nav-item[data-tab]');
    const contentTabs = document.querySelectorAll('.content-tab');
    
    console.log('Tab switching initialized:', navItems.length, 'nav items,', contentTabs.length, 'content tabs');
    
    navItems.forEach(navItem => {
        navItem.addEventListener('click', function() {
            const tabName = this.getAttribute('data-tab');
            console.log('Switching to tab:', tabName);
            
            // Remove active class from all nav items
            navItems.forEach(item => item.classList.remove('active'));
            
            // Add active class to clicked nav item
            this.classList.add('active');
            
            // Hide all content tabs
            contentTabs.forEach(tab => tab.classList.remove('active'));
            
            // Show selected content tab
            const selectedTab = document.getElementById(tabName + '-tab');
            if (selectedTab) {
                selectedTab.classList.add('active');
                console.log('Activated tab:', tabName + '-tab');
            } else {
                console.error('Tab not found:', tabName + '-tab');
            }
        });
    });
});

/**
 * Linker Real-Time Communication
 * Gestion du chat WebSocket et des notifications push
 */

class LinkerRealTime {
    constructor() {
        this.chatSocket = null;
        this.notificationSocket = null;
        this.isConnected = false;
    }

    /**
     * Initialiser la connexion WebSocket pour le chat
     * @param {number} conversationId - ID de la conversation
     */
    initChat(conversationId) {
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const chatUrl = `${protocol}//${window.location.host}/ws/chat/${conversationId}/`;
        
        this.chatSocket = new WebSocket(chatUrl);
        
        // Connexion établie
        this.chatSocket.onopen = (e) => {
            console.log('Chat WebSocket connecté');
            this.isConnected = true;
            this.updateConnectionStatus(true);
        };
        
        // Réception d'un message
        this.chatSocket.onmessage = (e) => {
            const data = JSON.parse(e.data);
            
            if (data.type === 'notification') {
                this.showNotification(data.title, data.message);
            } else {
                this.appendMessage(data);
            }
        };
        
        // Erreur
        this.chatSocket.onerror = (e) => {
            console.error('Chat WebSocket erreur:', e);
            this.updateConnectionStatus(false);
        };
        
        // Déconnexion
        this.chatSocket.onclose = (e) => {
            console.log('Chat WebSocket déconnecté');
            this.isConnected = false;
            this.updateConnectionStatus(false);
            
            // Tentative de reconnexion après 3 secondes
            setTimeout(() => {
                console.log('Tentative de reconnexion...');
                this.initChat(conversationId);
            }, 3000);
        };
    }

    /**
     * Envoyer un message via WebSocket
     * @param {string} message - Contenu du message
     * @param {number} senderId - ID de l'expéditeur
     */
    sendMessage(message, senderId) {
        if (this.chatSocket && this.isConnected) {
            this.chatSocket.send(JSON.stringify({
                'message': message,
                'sender_id': senderId
            }));
        } else {
            console.error('WebSocket non connecté');
            alert('Connexion perdue. Rechargement de la page...');
            location.reload();
        }
    }

    /**
     * Ajouter un message à l'interface
     * @param {Object} data - Données du message
     */
    appendMessage(data) {
        const messageContainer = document.getElementById('message-container');
        if (!messageContainer) return;

        const currentUserId = document.body.dataset.currentUserId;
        const isCurrentUser = data.sender_id == currentUserId;
        
        const messageDiv = document.createElement('div');
        messageDiv.className = `mb-4 ${isCurrentUser ? 'text-right' : ''}`;
        
        messageDiv.innerHTML = `
            <div class="inline-block max-w-xs lg:max-w-md px-4 py-2 rounded-lg ${
                isCurrentUser ? 'bg-blue-600 text-white' : 'bg-gray-200 text-gray-800'
            }">
                <p>${this.escapeHtml(data.message)}</p>
                <p class="text-xs mt-1 ${isCurrentUser ? 'text-blue-100' : 'text-gray-500'}">
                    ${data.timestamp}
                </p>
            </div>
        `;
        
        messageContainer.appendChild(messageDiv);
        messageContainer.scrollTop = messageContainer.scrollHeight;
    }

    /**
     * Initialiser les notifications en temps réel
     */
    initNotifications() {
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const notifUrl = `${protocol}//${window.location.host}/ws/notifications/`;
        
        this.notificationSocket = new WebSocket(notifUrl);
        
        this.notificationSocket.onopen = (e) => {
            console.log('Notification WebSocket connecté');
        };
        
        this.notificationSocket.onmessage = (e) => {
            const data = JSON.parse(e.data);
            
            if (data.type === 'notification') {
                this.showBrowserNotification(data.title, data.message, data.link);
                this.updateNotificationBadge();
            }
        };
        
        this.notificationSocket.onerror = (e) => {
            console.error('Notification WebSocket erreur:', e);
        };
        
        this.notificationSocket.onclose = (e) => {
            console.log('Notification WebSocket déconnecté');
            
            // Tentative de reconnexion
            setTimeout(() => {
                this.initNotifications();
            }, 5000);
        };
    }

    /**
     * Afficher une notification navigateur
     * @param {string} title - Titre
     * @param {string} message - Message
     * @param {string} link - Lien optionnel
     */
    showBrowserNotification(title, message, link = '') {
        // Notification in-app
        this.showNotification(title, message);
        
        // Notification navigateur si permission accordée
        if ('Notification' in window && Notification.permission === 'granted') {
            const notif = new Notification(title, {
                body: message,
                icon: '/static/images/logo.png',
                tag: 'linker-notification'
            });
            
            if (link) {
                notif.onclick = () => {
                    window.location.href = link;
                };
            }
        }
    }

    /**
     * Afficher une notification in-app
     * @param {string} title - Titre
     * @param {string} message - Message
     */
    showNotification(title, message) {
        const notificationContainer = document.getElementById('notification-container');
        if (!notificationContainer) return;
        
        const notifDiv = document.createElement('div');
        notifDiv.className = 'bg-white border-l-4 border-blue-500 p-4 mb-2 shadow-md rounded animate-slide-in';
        notifDiv.innerHTML = `
            <div class="flex justify-between items-start">
                <div>
                    <h4 class="font-semibold text-sm">${this.escapeHtml(title)}</h4>
                    <p class="text-sm text-gray-600">${this.escapeHtml(message)}</p>
                </div>
                <button onclick="this.parentElement.parentElement.remove()" class="text-gray-400 hover:text-gray-600">
                    ×
                </button>
            </div>
        `;
        
        notificationContainer.appendChild(notifDiv);
        
        // Auto-suppression après 5 secondes
        setTimeout(() => {
            notifDiv.style.opacity = '0';
            notifDiv.style.transition = 'opacity 0.5s';
            setTimeout(() => notifDiv.remove(), 500);
        }, 5000);
    }

    /**
     * Demander la permission pour les notifications navigateur
     */
    requestNotificationPermission() {
        if ('Notification' in window && Notification.permission === 'default') {
            Notification.requestPermission().then(permission => {
                if (permission === 'granted') {
                    console.log('Permission notifications accordée');
                }
            });
        }
    }

    /**
     * Mettre à jour le badge de notifications
     */
    updateNotificationBadge() {
        const badge = document.getElementById('notification-badge');
        if (badge) {
            let count = parseInt(badge.textContent) || 0;
            count++;
            badge.textContent = count;
            badge.style.display = 'flex';
        }
    }

    /**
     * Mettre à jour le statut de connexion
     * @param {boolean} connected - État de connexion
     */
    updateConnectionStatus(connected) {
        const statusIndicator = document.getElementById('connection-status');
        if (statusIndicator) {
            statusIndicator.className = connected ? 'status-connected' : 'status-disconnected';
            statusIndicator.textContent = connected ? 'Connecté' : 'Déconnecté';
        }
    }

    /**
     * Échapper le HTML pour éviter les XSS
     * @param {string} text - Texte à échapper
     * @returns {string} Texte sécurisé
     */
    escapeHtml(text) {
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }

    /**
     * Fermer toutes les connexions
     */
    close() {
        if (this.chatSocket) {
            this.chatSocket.close();
        }
        if (this.notificationSocket) {
            this.notificationSocket.close();
        }
    }
}

// Instance globale
const linkerRealTime = new LinkerRealTime();

// Initialisation automatique au chargement de la page
document.addEventListener('DOMContentLoaded', () => {
    // Demander permission notifications
    linkerRealTime.requestNotificationPermission();
    
    // Initialiser les notifications si connecté
    if (document.body.dataset.userId) {
        linkerRealTime.initNotifications();
    }
});

// Export pour utilisation dans d'autres scripts
if (typeof module !== 'undefined' && module.exports) {
    module.exports = LinkerRealTime;
}

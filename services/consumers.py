import json
from django.db.models import Q
from django.core.cache import cache
from django.urls import reverse
from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from django.utils import timezone
from .models import Message, Conversation, Notification
from .utils import detect_contact_info, contact_blocked_message


PRESENCE_COUNT_KEY = "presence_count_{}"
SEEN_KEY = "seen_{}"
LAST_SEEN_KEY = "last_seen_{}"
# Présence considérée "en ligne" tant que le socket envoie un ping au moins toutes les 30s
PRESENCE_TTL = 90


class ChatConsumer(AsyncWebsocketConsumer):
    """
    Consumer WebSocket pour le chat en temps réel
    Gère les connexions, envoi et réception de messages
    """
    
    async def connect(self):
        """Connexion au WebSocket"""
        self.room_name = self.scope['url_route']['kwargs']['conversation_id']
        self.room_group_name = f'chat_{self.room_name}'
        
        # Récupérer les participants pour optimiser les envois futurs
        conversation = await self.get_conversation_data(self.room_name)
        if not conversation:
            await self.close()
            return

        self.client_id = conversation['client_id']
        self.provider_id = conversation['provider_id']
        
        # SECURITE : seuls les deux participants de la conversation peuvent s'y connecter
        user = self.scope.get("user")
        if not user.is_authenticated or (
            user.id != self.client_id and user.id != self.provider_id
        ):
            await self.close()
            return
        
        # Rejoindre le groupe de conversation
        await self.channel_layer.group_add(
            self.room_group_name,
            self.channel_name
        )
        
        await self.accept()
        
        # Marquer les messages comme lus
        user = self.scope["user"]
        if user.is_authenticated:
            await self.mark_messages_as_read(self.room_name, user.id)

    async def disconnect(self, close_code):
        """Déconnexion du WebSocket"""
        if hasattr(self, 'room_group_name'):
            await self.channel_layer.group_discard(
                self.room_group_name,
                self.channel_name
            )

    async def receive(self, text_data):
        """Réception d'un message du WebSocket"""
        text_data_json = json.loads(text_data)
        message_content = (text_data_json.get('message') or '').strip()
        
        # SECURITE : l'expéditeur est toujours l'utilisateur authentifié (jamais un id client fourni)
        user = self.scope.get("user")
        if not user.is_authenticated:
            return
        sender_id = user.id
        
        if not message_content:
            return
        
        # Quota d'abonnement : même règle que le POST HTTP (limite messagerie)
        from .utils import check_user_subscription_limits
        is_allowed, msg = await self.check_messaging_limit(user)
        if not is_allowed:
            await self.send(text_data=json.dumps({
                'type': 'error',
                'message': msg,
            }))
            return

        # Blocage anti-contournement : aucune coordonnée de contact direct
        contact_types = detect_contact_info(message_content)
        if contact_types:
            await self.send(text_data=json.dumps({
                'type': 'error',
                'message': contact_blocked_message(contact_types),
            }))
            return

        # Sauvegarder le message en base de données (Optimisé : 1 seule requête)
        message_data = await self.save_message_optimized(
            self.room_name,
            sender_id,
            message_content
        )
        
        # Envoyer le message au groupe (version désinfectée)
        await self.channel_layer.group_send(
            self.room_group_name,
            {
                'type': 'chat_message',
                'message': message_data['content'],
                'sender_id': sender_id,
                'sender_username': message_data['sender_username'],
                'timestamp': message_data['timestamp'],
                'message_id': message_data['id'],
                'has_attachment': False,
                'attachment_url': None,
                'attachment_name': None
            }
        )

        
        # Déterminer le destinataire et le lien correct
        if str(self.provider_id) == str(sender_id):
            recipient_id = self.client_id
            notif_link = reverse('client_conversation_detail', args=[self.room_name])
        else:
            recipient_id = self.provider_id
            notif_link = reverse('provider_conversation_detail', args=[self.room_name])
        
        # Créer la notification (Optimisé)
        await self.create_notification_optimized(
            recipient_id,
            'Nouveau message',
            f"{message_data['sender_username']} vous a envoyé un message",
            notif_link
        )

    async def chat_message(self, event):
        """Envoi d'un message au WebSocket"""
        # Envoyer le message au client
        await self.send(text_data=json.dumps(event))

    @database_sync_to_async
    def check_messaging_limit(self, user):
        """Vérifie le quota de messagerie de l'abonnement (même règle que le POST HTTP)."""
        from .utils import check_user_subscription_limits
        return check_user_subscription_limits(user, 'messaging')

    @database_sync_to_async
    def get_conversation_data(self, conversation_id):
        """Récupère les IDs des participants en une fois"""
        try:
            conv = Conversation.objects.values('client_id', 'provider_id').get(id=conversation_id)
            return conv
        except Conversation.DoesNotExist:
            return None

    @database_sync_to_async
    def save_message_optimized(self, conversation_id, sender_id, content):
        """Sauvegarde optimisée sans fetch d'objets inutiles"""
        message = Message.objects.create(
            conversation_id=conversation_id,
            sender_id=sender_id,
            content=content,
            is_read=False
        )
        # Touch conversation updated_at
        Conversation.objects.filter(id=conversation_id).update(updated_at=timezone.now())
        
        return {
            'id': message.id,
            'content': message.content,
            'sender_username': message.sender.username,
            'timestamp': message.created_at.strftime('%H:%M')
        }


    @database_sync_to_async
    def create_notification_optimized(self, user_id, title, message, link):
        """Création de notification sans fetch de User"""
        Notification.objects.create(
            user_id=user_id,
            type=Notification.NotificationType.MESSAGE_RECEIVED,
            title=title,
            message=message,
            link=link
        )

    @database_sync_to_async
    def mark_messages_as_read(self, conversation_id, user_id):
        """Marquer les messages comme lus"""
        Message.objects.filter(
            conversation_id=conversation_id,
            is_read=False
        ).exclude(sender_id=user_id).update(is_read=True)


class NotificationConsumer(AsyncWebsocketConsumer):
    """
    Consumer WebSocket pour les notifications en temps réel.
    Sert aussi de canal de présence type WhatsApp : tant que le socket
    est ouvert (ou que le ping arrive), l'utilisateur est "en ligne".
    Les changements de statut sont diffusés aux partenaires de conversation.
    """

    async def connect(self):
        """Connexion au WebSocket de notifications"""
        self.user = self.scope["user"]

        if self.user.is_authenticated:
            self.group_name = f'notifications_{self.user.id}'

            # Rejoindre le groupe de notifications de l'utilisateur
            await self.channel_layer.group_add(
                self.group_name,
                self.channel_name
            )

            await self.accept()

            # Présence : passer en ligne et prévenir les partenaires de conversation
            await self.mark_online()
        else:
            await self.close()

    async def disconnect(self, close_code):
        """Déconnexion du WebSocket"""
        if self.user.is_authenticated:
            if hasattr(self, 'group_name'):
                await self.channel_layer.group_discard(
                    self.group_name,
                    self.channel_name
                )
            # Présence : passer hors ligne et prévenir les partenaires de conversation
            await self.mark_offline()

    async def receive(self, text_data):
        """Réception d'un message (heartbeat ping/pong) sur le socket notifications"""
        try:
            data = json.loads(text_data)
        except json.JSONDecodeError:
            return

        if data.get('type') == 'ping':
            # Rafraîchir la fenêtre de présence et répondre
            await self.refresh_presence()
            await self.send(text_data=json.dumps({'type': 'pong'}))

    async def send_notification(self, event):
        """Envoi d'une notification au WebSocket"""
        await self.send(text_data=json.dumps({
            'type': 'notification',
            'title': event['title'],
            'message': event['message'],
            'link': event.get('link', ''),
            'timestamp': event.get('timestamp', '')
        }))

    async def send_presence(self, event):
        """Diffusion d'un changement de présence d'un autre utilisateur"""
        await self.send(text_data=json.dumps({
            'type': 'presence',
            'user_id': event['user_id'],
            'online': event['online'],
            'last_seen': event.get('last_seen', ''),
        }))

    # ─────────────────────────── Présence ───────────────────────────

    async def mark_online(self):
        """Compte le socket comme connecté ; au premier socket, diffuse "en ligne" aux partenaires."""
        user_id = self.user.id
        count = await self.incr_presence_count(user_id)
        if count == 1:
            now = timezone.now()
            cache.set(SEEN_KEY.format(user_id), True, PRESENCE_TTL)
            cache.set(LAST_SEEN_KEY.format(user_id), now, 604800)
            await self.broadcast_presence(user_id, online=True, last_seen=now)

    async def refresh_presence(self):
        """Heartbeat : prolonge la fenêtre de présence."""
        if cache.get(SEEN_KEY.format(self.user.id)):
            cache.set(SEEN_KEY.format(self.user.id), True, PRESENCE_TTL)

    async def mark_offline(self):
        """Décrémente le compteur ; au dernier socket fermé, diffuse "hors ligne" aux partenaires."""
        user_id = self.user.id
        count = await self.decr_presence_count(user_id)
        if count <= 0:
            now = timezone.now()
            cache.set(LAST_SEEN_KEY.format(user_id), now, 604800)
            cache.delete(SEEN_KEY.format(user_id))
            await self.broadcast_presence(user_id, online=False, last_seen=now)

    async def broadcast_presence(self, user_id, online, last_seen):
        """Prévient les utilisateurs ayant une conversation avec user_id du changement de statut."""
        partner_ids = await self.get_conversation_partner_ids(user_id)
        for partner_id in partner_ids:
            await self.channel_layer.group_send(
                f'notifications_{partner_id}',
                {
                    'type': 'send.presence',
                    'user_id': user_id,
                    'online': online,
                    'last_seen': last_seen.isoformat(),
                }
            )

    @database_sync_to_async
    def incr_presence_count(self, user_id):
        key = PRESENCE_COUNT_KEY.format(user_id)
        count = cache.get(key, 0) + 1
        cache.set(key, count, 604800)
        return count

    @database_sync_to_async
    def decr_presence_count(self, user_id):
        key = PRESENCE_COUNT_KEY.format(user_id)
        count = max(cache.get(key, 0) - 1, 0)
        cache.set(key, count, 604800)
        return count

    @database_sync_to_async
    def get_conversation_partner_ids(self, user_id):
        """Retourne les ids des utilisateurs en conversation avec user_id."""
        pairs = Conversation.objects.filter(
            Q(client_id=user_id) | Q(provider_id=user_id)
        ).values_list('client_id', 'provider_id')
        partners = set()
        for client_id, provider_id in pairs:
            if str(client_id) != str(user_id):
                partners.add(client_id)
            if str(provider_id) != str(user_id):
                partners.add(provider_id)
        return list(partners)

    @staticmethod
    async def send_to_user(user_id, title, message, link=''):
        """Envoyer une notification à un utilisateur spécifique"""
        from channels.layers import get_channel_layer
        
        channel_layer = get_channel_layer()
        group_name = f'notifications_{user_id}'
        
        await channel_layer.group_send(
            group_name,
            {
                'type': 'send.notification',
                'title': title,
                'message': message,
                'link': link,
                'timestamp': timezone.now().strftime('%H:%M')
            }
        )

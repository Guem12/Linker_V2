from django import template

register = template.Library()


@register.filter(name='fcfa')
def fcfa(value):
    """
    Formate un nombre entier avec des espaces comme séparateurs de milliers
    et affiche l'unité FCFA.
    Ex: 1000000 → '1 000 000 FCFA'
    """
    try:
        value = int(value)
        # Formatage avec espaces (style français/malien: 1 000 000)
        formatted = '{:,}'.format(value).replace(',', '\u00a0')  # espace insécable
        return f"{formatted} FCFA"
    except (ValueError, TypeError):
        return "0 FCFA"


@register.filter(name='fcfa_no_unit')
def fcfa_no_unit(value):
    """
    Formate un nombre entier avec des espaces comme séparateurs de milliers
    sans afficher l'unité FCFA. Utile pour les tableaux ou les input groups.
    Ex: 1000000 → '1 000 000'
    """
    try:
        value = int(value)
        formatted = '{:,}'.format(value).replace(',', '\u00a0')  # espace insécable
        return formatted
    except (ValueError, TypeError):
        return '0'

@register.filter(name='split_path_last')
def split_path_last(value):
    """
    Retourne la dernière partie d'un chemin (le nom du fichier)
    Ex: 'messages/attachments/devis.pdf' → 'devis.pdf'
    """
    if not value:
        return ""
    return str(value).split('/')[-1]


@register.filter(name='split')
def split(value, key=','):
    """
    Sépare une chaîne de caractères selon un délimiteur donné.
    Ex: "a,b,c"|split:"," -> ['a', 'b', 'c']
    """
    if not value:
        return []
    return str(value).split(key)


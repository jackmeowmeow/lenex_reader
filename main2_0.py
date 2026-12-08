#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Wed Jul  2 16:44:39 2025

@author: jackmeowmeow
"""

import xml.etree.ElementTree as ET
from lenex_results import read_results
from wikitext import create_wikitables


def read_lenex_file_event(lenex_filename):
    """Read Lenex file and extract event information"""
    try:
        tree = ET.parse(lenex_filename)
        root = tree.getroot()
        
        event_data = []
        
        for event in root.findall('.//EVENT'):
            id_event = event.get('eventid', '')
            gender_event = event.get('gender','')
            name_event = event.find('SWIMSTYLE')
            rounds = event.get('round','')
            
            if name_event is not None:
                distance_event = name_event.get('distance', '')
                stroke_event = name_event.get('stroke','').title()
                name = f'{distance_event}m {stroke_event} {gender_event}'.strip()
                if distance_event == '400' or distance_event == '800' or distance_event == '1500':
                    semis = 'no'
                else:
                    semis = 'yes'
                if id_event and name:
                    event_data.append({
                        'id_event': id_event,
                        'gender_event': gender_event,
                        'event_name': name,
                        'event_round': rounds,
                        'semis': semis
                    })
                
        return event_data
        
    except FileNotFoundError:
        print(f"Error: Lenex file '{lenex_filename}' not found.")
        return []
    except ET.ParseError:
        print(f"Error: Could not parse '{lenex_filename}'. Make sure it's a valid XML/Lenex file.")
        return []
    except Exception as e:
        print(f"Error reading Lenex file: {e}")
        return []
    
    
def read_lenex_file_results(lenex_filename, event_data):
    """Read individual results, retaining statuses and sorting numeric times."""
    return read_results(lenex_filename, event_data, wiki=True)

def create_content_with_swimmers(result_data, event_data):
    """Create Italian wikitables with valid positions and result statuses."""
    return create_wikitables(result_data, event_data, enhanced=True)

 
def main():
    lenex_filename = input("Enter Lenex XML filename (e.g., 'results.lef'): ").strip()
    
    if not lenex_filename:
        print("No filename provided. Exiting...")
        return
    
    print(f"Reading Lenex file: {lenex_filename}")
   
    event_data = read_lenex_file_event(lenex_filename)
    if not event_data:
        print("No event data found in the file.")
        return
    
    results_data = read_lenex_file_results(lenex_filename, event_data)
    if not results_data:
        print("No results data found in the file.")
        return
    
    content = create_content_with_swimmers(results_data, event_data)
    
    output_filename = "swimming_results.txt"
    with open(output_filename, 'w', encoding='utf-8') as file:
        file.write(content)
    
    print(f"Results written to '{output_filename}' successfully!")
    print(f"Processed {len(event_data)} events with {sum(len(r) for r in results_data)} total results.")

if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        from export_wikipedia import main as export_main
        sys.exit(export_main())
    main()
